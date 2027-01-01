"""From speeds to chances: how likely is every number of bikes, some minutes from now?

The model says how fast bikes leave and arrive. This follows the bike count event by event, and
never lets it go below zero or above the size of the station. It is plain math, so the web app can
answer any waiting time without running a model. The explanation is in notebook 4, and
`web/src/lib/chain.ts` does the same in the browser.
"""

import numpy as np

REACH = 20  # follows changes of up to 20 bikes


def chances(
    bikes: np.ndarray, room: np.ndarray, speeds: np.ndarray, minutes: float | np.ndarray
) -> np.ndarray:
    """The chance of every change from -20 to +20 bikes. One line per station.

    bikes, room  bikes now, and the most the station can hold
    speeds       station x scenario x (bikes leaving per 30 min, arriving per 30 min, share)
    minutes      one waiting time for all, or one per station
    """
    half_hours = np.reshape(np.asarray(minutes, dtype="float64") / 30, (-1, 1))
    leave, arrive, share = np.moveaxis(np.asarray(speeds, dtype="float64"), 2, 0)
    moves = np.arange(-REACH, REACH + 1)
    count = np.asarray(bikes)[:, None] + moves
    can_leave = ((count > 0) & (moves > -REACH))[:, None]
    can_arrive = ((count < np.asarray(room)[:, None]) & (moves < REACH))[:, None]

    # Every event is one bike leaving or arriving. An impossible event changes nothing.
    events = np.maximum((leave + arrive) * half_hours, 1e-4)
    down = (leave / (leave + arrive))[..., None] * can_leave
    up = (arrive / (leave + arrive))[..., None] * can_arrive

    now = np.zeros((*leave.shape, len(moves)))
    now[..., REACH] = 1  # after 0 events we are sure of the count
    log_weight, total = -events, np.zeros_like(now)
    most = events.max(initial=0)
    for number in range(int(most + 4.5 * most**0.5 + 7)):
        total += np.exp(log_weight)[..., None] * now
        log_weight = log_weight + np.log(events) - np.log(number + 1)
        fell, rose = np.zeros_like(now), np.zeros_like(now)
        fell[..., :-1] = (now * down)[..., 1:]
        rose[..., 1:] = (now * up)[..., :-1]
        now = fell + rose + now * (1 - down - up)
    return (total * share[..., None]).sum(axis=1)


def chance_of(
    want: str,
    many: int,
    bikes: np.ndarray,
    room: np.ndarray,
    speeds: np.ndarray,
    minutes: float | np.ndarray,
) -> np.ndarray:
    """The chance to find at least this many bikes (want="bike") or free docks (want="dock")."""
    bikes, room = np.asarray(bikes), np.asarray(room)
    count = bikes[:, None] + np.arange(-REACH, REACH + 1)
    enough = count >= many if want == "bike" else room[:, None] - count >= many
    return (chances(bikes, room, speeds, minutes) * enough).sum(axis=1).clip(0, 1)
