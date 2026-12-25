from services.stats import percentile, welch_t_test


def test_percentile_median():
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3


def test_percentile_empty():
    assert percentile([], 0.95) == 0.0


def test_percentile_p99_upper_bound():
    values = list(range(1, 101))
    assert percentile(values, 0.99) >= 98


def test_welch_t_test_on_identical_constant_samples_has_no_result():
    # every row scoring 0 in both runs: scipy returns NaN, which broke the comparison endpoint
    assert welch_t_test([0.0, 0.0, 0.0], [0.0, 0.0, 0.0]) == {"statistic": None, "p_value": None}
