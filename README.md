# Experiments with Contraction Hierarchies

This project implements Contraction Hierarchies (CH), a preprocessing method for speeding up point-to-point shortest-path queries on weighted road networks. It compares CH routes with Dijkstra's algorithm, checks that their distances agree, and records query and graph statistics. The experiments extend the paper's evaluation with generated graph families as well as California, New York, Texas, and merged road-network data when those datasets are available locally.

The implementation contracts vertices in a fixed degree-based order, uses bounded witness searches to decide when shortcuts are needed, and searches the resulting hierarchy for routes. Shortcut edges retain their child edges so the route can be unpacked into original network vertices.

## Features and how to run

The project uses Python 3 and the standard library; no third-party packages are required for routing, graph generation, or tests. Run commands from the `Contraction Hierarchies/` repository directory.

### Find a route

`--find` runs one algorithm (CH by default). Supply two integer node IDs, or use `rand` to pick two distinct IDs:

```sh
python project_cli.py --find 12 31
python project_cli.py --find 12 31 --algo dijkstra --data small
python project_cli.py --find rand --data medium --verbose
```

The default bundled network is `tiny`. Choose `tiny`, `small`, or `medium` with `--data`.

### Compare Dijkstra and CH

`--compare` runs both algorithms on the same route and reports their distances, paths, operation counts, and timings:

```sh
python project_cli.py --compare 12 31 --data tiny
python project_cli.py --compare rand --data medium
```

For a custom road network, provide both TSV files:

```sh
python project_cli.py --compare 12 31 --nodes path/to/nodes.tsv --edges path/to/edges.tsv
```

The `nodes.tsv` header must include `id`, `name`, `kind`, and `pass_time`. The `edges.tsv` header must include `u`, `v`, `minutes`, `capacity`, and `oneway`. Node IDs and road endpoints are integers; `kind` is `junction`, `zone`, or `shelter`; and `oneway` is `1` or `0`. A two-way road (`oneway=0`) creates arcs in both directions. `pass_time` is charged when leaving a junction. See `data/instances/tiny/` for examples. The custom CLI loader expects this road-network schema; the distance-weighted real-world TSV format described below is loaded by the experiment code instead.

Add `--counters` to a `--find` or `--compare` run to write aggregate counters to `counters.txt` in the current directory. Add `--verbose` to print progress to standard error.

### Run an experiment

Generated-graph experiments accept `--n`, `--seed`, and `--directed`. The Erdős–Rényi generator also accepts `--probability`; the balanced-tree generator accepts `--degree`. Grid size `n` means an `n`-by-`n` grid (`n²` vertices).

```sh
python project_cli.py --experiment erdos_renyi --n 100 --probability 0.1 --seed 7
python project_cli.py --experiment grid_graph --n 10 --seed 7
python project_cli.py --experiment balanced_tree --n 100 --degree 3
```

The available experiment names are `erdos_renyi`, `cycle`, `complete_graph`, `path_graph`, `random_trees`, `balanced_tree`, `grid_graph`, `california`, `new_york`, `texas` (or `tx`), and `merged`. Real-network experiments expect their corresponding local files under `data/real-life-examples/`. Choose a different report directory with `--output-dir`:

```sh
python project_cli.py --experiment texas --output-dir /tmp/ch-results
```

Each CLI experiment compares one default source-target pair and writes a uniquely named text report. To run the configured generated-graph size sweep (25, 50, 100, and 200 nodes, plus grids up to 20-by-20), use:

```sh
python experiments.py
```

That script saves reports beneath `data/results/`. Its real-network runs are currently commented out; run those individually with `project_cli.py --experiment ...` when the data is available.

## Testing coverage

The tests use Python's built-in `unittest` framework. From this directory, run:

```sh
python -m unittest discover -v
```

Coverage includes graph generation, road-network input validation, shortest-distance agreement between CH and Dijkstra across all pairs on test networks, CH path validity and shortcut unpacking, counters, CLI argument handling, and experiment input/output behavior.

## Things to keep in mind and limitations

- The experiment reports compare one route at a time. They do not currently compute averages over a multi-query workload, memory usage, or the number of queries needed to amortize preprocessing.
- The CH node order is a fixed degree-difference ordering. It is not the full dynamic priority strategy used in production CH implementations, so results may depend strongly on graph structure and may not match the paper's performance.
- Distances are compared exactly. Generated and road-network weights are nonnegative; the road-network TSV loader requires positive integer travel times.
- `data/real-life-examples/` contains converted distance-weighted network tables in the current workspace, but these files may be omitted from a checkout because of their size and ignore rules. The loaders expect `node.tsv` with an `id` column and `edges.tsv` with `u`, `v`, and `distance` or `length` columns (or the generator form `node_id_from`, `node_id_to`, and `weight`). Node IDs remain strings, edge direction is preserved, and distance units are not converted. These tables are for `experiments.py`'s real-network functions, not the road-network CLI's `--nodes`/`--edges` format.
- Experiment reports are saved to `results/` by default for a single CLI experiment; the full generated sweep saves under `data/results/`. Repeated runs are retained as separate files.
- The project tests algorithmic correctness on manageable instances. Large real-world preprocessing can take substantially longer and use more memory than the generated examples.

## Credits

Andres Serna, Javier Zavala, and Joshua Yoshioka

Advanced Algorithms 4367, Fall 2026

St. Edward's University

Repository: [Contraction Hierarchies](https://github.com/andresnserna/Contraction-Hierarchies)
