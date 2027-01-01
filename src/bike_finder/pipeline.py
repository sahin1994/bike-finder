"""The jobs in Dagster. A thin layer: the work itself is in `retraining.py`.

retrain             check, train, compare and save, for both models, one after the other
go_live             lets one version answer in the app. Also the way back to an older version
stop_running_along  turns down a version that runs along
"""

import dagster as dg

from bike_finder import retraining
from bike_finder.config import MODELS, Settings
from bike_finder.registry import Registry
from bike_finder.store import Store


@dg.op
def check_readings(context: dg.OpExecutionContext) -> dict:
    """Joins the archive with our own readings. Stops here if they are too few, or broken."""
    settings = Settings()
    store = Store(settings.database)
    try:
        since = Registry(settings.mlflow).data_until()
        plan = retraining.gather(settings, store.stations(), since)
    except (retraining.NotReady, LookupError) as problem:
        raise dg.Failure(str(problem), allow_retries=False) from problem
    finally:
        store.close()
    context.add_output_metadata(plan)
    return plan


def steps_for(name: str):
    """The three steps of one model. Each runs in its own process (see `one_by_one`)."""

    @dg.op(name=f"train_{name}")
    def train(context: dg.OpExecutionContext, plan: dict) -> dict:
        about = retraining.train(name, Settings(), plan)
        facts = ("version", "learned_from", "learned_until", "examples")
        context.add_output_metadata({key: about[key] for key in facts})
        return plan

    @dg.op(name=f"compare_{name}")
    def compare(context: dg.OpExecutionContext, plan: dict) -> dict:
        result = retraining.compare(name, Settings(), plan)
        context.add_output_metadata(result)
        return result

    @dg.op(name=f"save_{name}")
    def save(context: dg.OpExecutionContext, result: dict) -> int:
        settings = Settings()
        number = retraining.keep(name, settings, Registry(settings.mlflow), result)
        context.log.info(f"{name} version {number}: {result['why']}")
        return number

    return train, compare, save


# Every step gets its own process, because PyTorch and LightGBM crash together. One at a time, so
# this computer stays usable.
one_by_one = dg.multiprocess_executor.configured({"max_concurrent": 1})


@dg.job(executor_def=one_by_one)
def retrain():
    plan = check_readings()
    for name in MODELS:
        train, compare, save = steps_for(name)
        save(compare(train(plan)))


class Choice(dg.Config):
    model: str
    version: int


@dg.op
def put_in_place(context: dg.OpExecutionContext, config: Choice) -> None:
    settings = Settings()
    retraining.go_live(config.model, config.version, settings, Registry(settings.mlflow))
    context.log.info(f"{config.model} version {config.version} is live")


@dg.job(name="go_live")
def go_live():
    put_in_place()


class Which(dg.Config):
    model: str


@dg.op
def remove(config: Which) -> None:
    settings = Settings()
    retraining.stop_running_along(config.model, settings, Registry(settings.mlflow))


@dg.job(name="stop_running_along")
def stop_running_along():
    remove()


@dg.sensor(job=retrain, minimum_interval_seconds=600, default_status=dg.DefaultSensorStatus.RUNNING)
def a_week_of_new_readings():
    """Counts recorded hours, not days: a computer that sleeps at night records nothing then."""
    settings = Settings()
    try:
        since = Registry(settings.mlflow).data_until()
    except LookupError as problem:
        return dg.SkipReason(str(problem))
    hours = retraining.new_hours(settings.readings_folder, since)
    if hours < settings.enough_hours:
        return dg.SkipReason(f"{hours:.0f} of {settings.enough_hours:.0f} hours are recorded")
    # The same key never starts twice. So a training that failed waits for a person.
    return dg.RunRequest(run_key=since.isoformat())


defs = dg.Definitions(jobs=[retrain, go_live, stop_running_along], sensors=[a_week_of_new_readings])
