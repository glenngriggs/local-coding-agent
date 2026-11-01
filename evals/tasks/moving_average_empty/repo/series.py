def moving_average(values: list[float], window: int) -> list[float]:
    """Average of each run of `window` consecutive values.

    moving_average([1, 2, 3, 4], 2) -> [1.5, 2.5, 3.5]
    """
    averages = [sum(values[:window]) / window]
    for i in range(1, len(values) - window + 1):
        averages.append(sum(values[i : i + window]) / window)
    return averages


def normalize(values: list[float]) -> list[float]:
    top = max(values)
    return [v / top for v in values]
