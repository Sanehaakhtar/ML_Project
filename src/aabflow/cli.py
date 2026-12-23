"""`aab` command line: one command per pipeline stage (see dvc.yaml)."""

from __future__ import annotations

from typing import Annotated

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)
data = typer.Typer(no_args_is_help=True, help="Download source data.")
fields = typer.Typer(no_args_is_help=True, help="Detect and describe fields.")
crop = typer.Typer(no_args_is_help=True, help="Crop model calibration and simulation.")
model = typer.Typer(no_args_is_help=True, help="Yield model.")
plan = typer.Typer(no_args_is_help=True, help="Planner and backtest.")
for sub, name in (
    (data, "data"),
    (fields, "fields"),
    (crop, "crop"),
    (model, "model"),
    (plan, "plan"),
):
    app.add_typer(sub, name=name)


@data.command("weather")
def data_weather() -> None:
    from aabflow.data import weather

    weather.download()


@data.command("sentinel2")
def data_sentinel2() -> None:
    from aabflow.data import sentinel2

    sentinel2.download()


@data.command("osm")
def data_osm() -> None:
    from aabflow.data import osm

    osm.download()


@data.command("network")
def data_network() -> None:
    """The wider canal system around the area, for context on the map."""
    from aabflow.data import osm

    osm.download_network()


@data.command("soil")
def data_soil() -> None:
    from aabflow.data import rasters

    rasters.download_soil()


@data.command("landcover")
def data_landcover() -> None:
    from aabflow.data import rasters

    rasters.download_landcover()


@fields.command("delineate")
def fields_delineate(
    scene: Annotated[list[str] | None, typer.Option(help="Only these scenes (file stems)")] = None,
    force: Annotated[bool, typer.Option(help="Redo scenes that are already done")] = False,
) -> None:
    """Run Delineate Anything on each Sentinel-2 scene not done yet."""
    from aabflow.fields import delineate

    delineate.run(scene, force)


@fields.command("build")
def fields_build() -> None:
    from aabflow.fields import build

    build.build()


@fields.command("layout")
def fields_layout() -> None:
    """Recompute only the watercourse layout and commands from the saved fields."""
    from aabflow.fields import build

    build.relayout()


@fields.command("evaluate")
def fields_evaluate() -> None:
    from aabflow.fields import evaluate

    evaluate.evaluate()


@app.command("web-export")
def web_export() -> None:
    """Map layers for the web app."""
    from aabflow import webexport

    webexport.export()


@crop.command("calibrate")
def crop_calibrate() -> None:
    from aabflow.crop import calibrate

    calibrate.calibrate()


@crop.command("simulate")
def crop_simulate(n: int = typer.Option(None, help="Override sim.n_runs")) -> None:
    from aabflow.crop import simulate

    simulate.simulate(n)


@model.command("train")
def model_train() -> None:
    from aabflow.model import train

    train.train()


@model.command("regret")
def model_regret() -> None:
    """Check the model's choices against AquaCrop on held-out cases."""
    from aabflow.model import regret

    regret.evaluate()


@plan.command("season")
def plan_season() -> None:
    """Plan the current season for every supply case and fairness setting."""
    from aabflow.plan import season

    season.plan_current()


@data.command("yields")
def data_yields() -> None:
    """District wheat yields from the Punjab Crop Reporting Service."""
    from aabflow.data import yields

    yields.build()


@plan.command("backtest")
def plan_backtest() -> None:
    from aabflow.plan import backtest

    backtest.backtest()


@app.command("figures")
def report_figures(
    only: Annotated[list[str] | None, typer.Argument(help="Figure names; default all")] = None,
) -> None:
    """Draw the report figures into reports/figures from the pipeline outputs."""
    from aabflow import figures

    figures.run(only)


@app.command("run")
def run_scenario(run_id: str) -> None:
    """Run one queued scenario from data/runs/<id> (the app starts these)."""
    from aabflow import runs

    runs.execute(run_id)


@app.command("serve")
def serve(port: int = 8000, reload: bool = False) -> None:
    """Run the API."""
    import uvicorn

    uvicorn.run("aabflow.api.main:app", host="127.0.0.1", port=port, reload=reload)


if __name__ == "__main__":
    app()
