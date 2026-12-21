"""Machine learning: k-nearest neighbours predicts how many bays will be taken in each of the next 24 hours."""

from datetime import datetime, timedelta

import numpy as np

DAY, WEEK, TEST_HOURS = 24, 168, 14 * 24
HOUR = timedelta(hours=1)


def hourly_occupancy(sessions, now):
    """Cars parked at each full hour, from the first full day of history up to now."""
    start = datetime.fromisoformat(min(s["entered"] for s in sessions)).replace(hour=0, minute=0)
    hours = int((now - start) / HOUR) + 1
    change = np.zeros(hours + 1, int)

    def mark(moment):  # first full hour at or after the moment
        return min(hours, max(0, -((start - datetime.fromisoformat(moment)) // HOUR)))

    for s in sessions:
        change[mark(s["entered"])] += 1
        if s["exited"]:
            change[mark(s["exited"])] -= 1
    return start, np.cumsum(change[:hours])


def _features(start, counts, hours):
    """Time of day (on a circle, so 23:00 is next to 00:00), kind of day, and the counts 24 h and 168 h earlier.

    Both earlier counts are already known when forecasting one day ahead.
    """
    moments = [start + int(h) * HOUR for h in hours]
    angle = np.array([m.hour for m in moments]) * 2 * np.pi / 24
    weekday = np.array([m.weekday() for m in moments])
    return np.column_stack([
        4 * np.sin(angle), 4 * np.cos(angle), 2 * (weekday == 5), 4 * (weekday == 6),
        counts[hours - DAY] / 30, counts[hours - WEEK] / 15,
    ])


def predict(x_train, y_train, x, k):
    """Average the k most similar past hours, closer ones counting more."""
    distance = np.linalg.norm(x[:, None] - x_train[None], axis=2)
    nearest = np.argsort(distance, axis=1)[:, :k]
    weight = 1 / (np.take_along_axis(distance, nearest, axis=1) + 0.1)
    return (y_train[nearest] * weight).sum(axis=1) / weight.sum(axis=1)


def _error(predicted, actual):
    return float(np.abs(predicted - actual).mean())


def forecast(sessions, now, capacity):
    """Forecast 24 hours and report the honest error on the last two weeks, which tuning never saw."""
    if not sessions:
        return None
    start, counts = hourly_occupancy(sessions, now)
    hours = np.arange(WEEK, len(counts))
    if len(hours) < 3 * TEST_HOURS:
        return None
    x, y = _features(start, counts, hours), counts[hours]
    train, tune, test = slice(0, -2 * TEST_HOURS), slice(-2 * TEST_HOURS, -TEST_HOURS), slice(-TEST_HOURS, None)
    k = min((3, 5, 9, 15, 25), key=lambda k: _error(predict(x[train], y[train], x[tune], k), y[tune]))
    known = slice(0, -TEST_HOURS)
    future = np.arange(len(counts), len(counts) + DAY)
    predicted = predict(x, y, _features(start, counts, future), k).clip(0, capacity)
    return {
        "points": [
            {"at": (start + int(h) * HOUR).isoformat(timespec="minutes"), "occupied": round(float(p))}
            for h, p in zip(future, predicted)
        ],
        "k": k,
        "error": round(_error(predict(x[known], y[known], x[test], k), y[test]), 1),
        "baseline": round(_error(counts[hours[test] - WEEK], y[test]), 1),  # "same as last week"
        "trained_on": len(hours),
    }
