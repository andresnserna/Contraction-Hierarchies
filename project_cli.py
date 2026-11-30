"""Command-line entry point for point-to-point road-network routing."""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import experiments
from contraction_hierarchies import ContractionHierarchy
from graph_services import (
    Counters,
    compare_algorithms,
    find_path_ch,
    find_path_dijkstra,
    format_comparison,
    format_path_result,
    resolve_network,
)

DATASETS = ("tiny", "small", "medium")
EXPERIMENTS = (
    "erdos_renyi", "cycle", "complete_graph", "path_graph", "random_trees",
    "balanced_tree", "grid_graph", "california", "new_york", "texas", "tx", "merged",
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Find a shortest path, compare Dijkstra and Contraction Hierarchies, "
            "or run a saved routing experiment."
        ),
        epilog=(
            "Examples:\n"
            "  project_cli.py --find 12 31\n"
            "  project_cli.py --find rand --data small --algo dijkstra\n"
            "  project_cli.py --compare 12 31 --verbose\n"
            "  project_cli.py --compare rand --nodes custom-nodes.tsv --edges custom-edges.tsv\n"
            "  project_cli.py --experiment erdos_renyi --n 100 --probability 0.2 --seed 7\n"
            "  project_cli.py --experiment tx\n"
            "  project_cli.py --experiment balanced_tree --n 100 --degree 3\n\n"
            "Choose a dataset with --data tiny|small|medium (default: tiny), or "
            "provide both --nodes and --edges."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--find", nargs="+", metavar="NODE",
        help="find a path for U V, or use 'rand' to choose two distinct nodes",
    )
    modes.add_argument(
        "--experiment", type=str.lower, choices=EXPERIMENTS, metavar="NAME",
        help=("run one experiment and save its report; choices: "
              "erdos_renyi, cycle, complete_graph, path_graph, random_trees, "
              "balanced_tree, grid_graph, california, new_york, texas (or tx), merged"),
    )
    modes.add_argument(
        "--compare", nargs="+", metavar="NODE",
        help="compare Dijkstra and CH for U V, or use 'rand' for two distinct nodes",
    )
    parser.add_argument("--nodes", type=Path, help="custom nodes TSV (requires --edges)")
    parser.add_argument("--edges", type=Path, help="custom edges TSV (requires --nodes)")
    parser.add_argument(
        "--data", type=str.lower, choices=DATASETS,
        help="bundled dataset: tiny, small, or medium (default: tiny)",
    )
    parser.add_argument(
        "--algo", choices=("dijkstra", "ch"),
        help="algorithm for --find: dijkstra or ch (default: ch); --compare always runs both",
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="print progress from the selected algorithm(s) and metrics to stderr",
    )
    parser.add_argument(
        "--counters", action="store_true",
        help="write operation, timing, and graph-size counters to counters.txt",
    )
    parser.add_argument("--n", type=int, default=100,
                        help="node count for generated experiments (default: 100; grid_graph uses an n-by-n grid)")
    parser.add_argument("--probability", type=float, default=0.2,
                        help="edge probability for erdos_renyi (default: 0.2)")
    parser.add_argument("--degree", type=int, default=3,
                        help="children per node for balanced_tree (default: 3)")
    parser.add_argument("--seed", type=int, help="random seed for generated graph weights/topology")
    parser.add_argument("--directed", action="store_true", help="generate a directed graph")
    parser.add_argument("--output-dir", type=Path,
                        help=f"directory for experiment reports (default: {experiments.RESULTS_DIR})")
    return parser


def _resolve_pair(spec: list[str] | None, parser: argparse.ArgumentParser) -> tuple[int, int] | None:
    if spec is None:
        parser.error(
            "you must specify a path to find with --find U V or --compare U V, "
            "or pass --find rand / --compare rand for a random pair"
        )
    if len(spec) == 1 and spec[0].lower() == "rand":
        return None
    if len(spec) != 2:
        parser.error("provide exactly two node IDs, or the single value 'rand'")
    try:
        return int(spec[0]), int(spec[1])
    except ValueError:
        parser.error("node IDs must be integers; use 'rand' for a random pair")


def _write_counters(counter: Counters) -> None:
    Path.cwd().joinpath("counters.txt").write_text(
        f"Relaxations\t{counter.relaxations}\n"
        f"Nodes_Settled\t{counter.nodes_settled}\n"
        f"PQ_Ops\t{counter.pq_ops}\n"
        f"Preprocessing_Time_Seconds\t{counter.preprocessing_time:.6f}\n"
        f"Query_Time_Seconds\t{counter.query_time:.6f}\n"
        f"Original_Directed_Edges\t{counter.original_edges}\n"
        f"CH_Shortcuts\t{counter.ch_shortcuts}\n"
        f"CH_Stored_Edges\t{counter.ch_edges}\n"
        f"CH_Query_Graph_Edges\t{counter.ch_query_edges}\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.experiment is None and args.find is None and args.compare is None:
        parser.error(
            "choose --find, --compare, or --experiment"
        )
    if args.experiment is not None:
        try:
            experiment_kwargs = {"output_dir": args.output_dir, "verbose": args.verbose}
            generated = args.experiment in {
                "erdos_renyi", "cycle", "complete_graph", "path_graph", "random_trees",
                "balanced_tree", "grid_graph",
            }
            if generated:
                experiment_kwargs.update(n=args.n, directed=args.directed, seed=args.seed)
                if args.experiment == "erdos_renyi":
                    experiment_kwargs["probability"] = args.probability
                if args.experiment == "balanced_tree":
                    experiment_kwargs["degree"] = args.degree
            function_name = {
                "balanced_tree": "experiment_balanced_trees",
                "tx": "experiment_texas",
            }.get(args.experiment, f"experiment_{args.experiment}")
            result = getattr(experiments, function_name)(**experiment_kwargs)
            report_dir = args.output_dir or experiments.RESULTS_DIR
            print(f"Experiment: {args.experiment}")
            print(f"Results: {report_dir}")
            print(format_comparison(result))
        except (OSError, ValueError, RuntimeError) as error:
            parser.error(str(error))
        return 0
    if args.algo is not None and args.compare is not None:
        parser.error("--algo applies only to --find; --compare always runs both algorithms")
    if (args.nodes is None) != (args.edges is None):
        parser.error("provide both --nodes and --edges together")
    if args.data is not None and args.nodes is not None:
        parser.error("choose either --data or the --nodes/--edges pair")

    pair_spec = args.find if args.find is not None else args.compare
    pair = _resolve_pair(pair_spec, parser)
    try:
        network = resolve_network(args.data, args.nodes, args.edges)
        if pair is None:
            if len(network.nodes) < 2:
                parser.error("a random path requires a dataset with at least two nodes")
            pair = tuple(random.sample(sorted(network.nodes), 2))
        source, target = pair
        if source not in network.nodes:
            parser.error(f"source node {source} does not exist in this dataset")
        if target not in network.nodes:
            parser.error(f"target node {target} does not exist in this dataset")

        if args.verbose:
            print(f"Loaded {len(network.nodes)} nodes and {len(network.roads)} roads; route {source} -> {target}", file=sys.stderr)
        if args.find is not None:
            counter = Counters(verbose=args.verbose)
            result = (
                find_path_dijkstra(network, source, target, counter)
                if args.algo == "dijkstra"
                else find_path_ch(network, source, target, counter)
            )
            print(format_path_result(result))
            counters = [counter]
        else:
            comparison = compare_algorithms(
                network, source, target,
                ch=ContractionHierarchy(network),
                verbose=args.verbose,
            )
            print(format_comparison(comparison))
            counters = [comparison.dijkstra.counters, comparison.ch.counters]
        if args.counters:
            aggregate = Counters()
            for counter in counters:
                aggregate.add(counter)
            _write_counters(aggregate)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
