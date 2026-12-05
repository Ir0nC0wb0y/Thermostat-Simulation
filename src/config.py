
"""Load and validate application configuration."""

from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class PlotConfig:
    """Plot display and file-output settings."""

    show_plots: bool
    save_plots: bool
    output_directory: Path
    dpi: int


def load_plot_config(config_path: Path | None = None) -> PlotConfig:
    """Load plotting settings from the project's config.toml.

    Relative output paths are resolved from the project root (the directory
    containing config.toml), not from the process's current working directory.
    """
    if config_path is None:
        project_root = Path(__file__).resolve().parent.parent
        config_path = project_root / "config.toml"
    else:
        config_path = Path(config_path).expanduser().resolve()
        project_root = config_path.parent

    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with config_path.open("rb") as config_file:
        config_data = tomllib.load(config_file)

    plotting = config_data.get("plotting", {})
    if not isinstance(plotting, dict):
        raise ValueError("The [plotting] section in config.toml must be a table.")

    show_plots = plotting.get("show_plots", False)
    save_plots = plotting.get("save_plots", True)
    output_directory = plotting.get("output_directory", "output/plots")
    dpi = plotting.get("dpi", 300)

    if not isinstance(show_plots, bool):
        raise ValueError("'plotting.show_plots' must be true or false.")
    if not isinstance(save_plots, bool):
        raise ValueError("'plotting.save_plots' must be true or false.")
    if not isinstance(output_directory, str) or not output_directory.strip():
        raise ValueError("'plotting.output_directory' must be a non-empty string.")
    if not isinstance(dpi, int) or isinstance(dpi, bool) or dpi <= 0:
        raise ValueError("'plotting.dpi' must be a positive integer.")

    output_path = Path(output_directory).expanduser()
    if not output_path.is_absolute():
        output_path = project_root / output_path

    return PlotConfig(
        show_plots=show_plots,
        save_plots=save_plots,
        output_directory=output_path.resolve(),
        dpi=dpi,
    )
