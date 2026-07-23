"""
Eval Comparator - Compare evaluation results across versions.

Provides EvalComparator for comparing results across versions,
statistical significance testing, and effect size analysis.
"""

import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class StatisticalTest:
    """Result of a statistical significance test."""
    test_name: str
    statistic: float
    p_value: float
    significant: bool
    confidence_level: float
    effect_size: float
    effect_size_name: str
    power: float
    interpretation: str
    metadata: Dict = field(default_factory=dict)


@dataclass
class MetricComparison:
    """Comparison of a single metric across versions."""
    metric_name: str
    value_a: float
    value_b: float
    difference: float
    relative_change: float
    statistical_test: Optional[StatisticalTest] = None
    interpretation: str = ""
    better: str = ""


@dataclass
class VersionComparison:
    """Full comparison between two versions."""
    version_a: str
    version_b: str
    metric_comparisons: Dict[str, MetricComparison]
    overall_change: float
    overall_significance: Optional[StatisticalTest] = None
    improvements: List[str]
    regressions: List[str]
    unchanged: List[str]
    summary: str
    recommendation: str


@dataclass
class EffectSizeResult:
    """Effect size calculation result."""
    name: str
    value: float
    interpretation: str
    practically_significant: bool


@dataclass
class PowerAnalysisResult:
    """Statistical power analysis result."""
    sample_size: int
    effect_size: float
    alpha: float
    power: float
    achieved_power: float
    required_sample_size: int
    interpretation: str


class EffectSizeCalculator:
    """Calculate various effect size measures."""

    @staticmethod
    def cohens_d(group_a: List[float], group_b: List[float]) -> EffectSizeResult:
        n_a, n_b = len(group_a), len(group_b)
        if n_a < 2 or n_b < 2:
            return EffectSizeResult("Cohen's d", 0.0, "Insufficient data", False)

        mean_a, mean_b = sum(group_a) / n_a, sum(group_b) / n_b
        var_a = sum((x - mean_a) ** 2 for x in group_a) / (n_a - 1)
        var_b = sum((x - mean_b) ** 2 for x in group_b) / (n_b - 1)
        pooled_std = math.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2))
        d = (mean_b - mean_a) / pooled_std if pooled_std > 0 else 0.0
        abs_d = abs(d)
        interp = "negligible" if abs_d < 0.2 else "small" if abs_d < 0.5 else "medium" if abs_d < 0.8 else "large"
        return EffectSizeResult("Cohen's d", d, interp, abs_d >= 0.2)

    @staticmethod
    def glass_delta(group_a: List[float], group_b: List[float]) -> EffectSizeResult:
        n_a, n_b = len(group_a), len(group_b)
        if n_a < 2 or n_b < 2:
            return EffectSizeResult("Glass's delta", 0.0, "Insufficient data", False)
        mean_a, mean_b = sum(group_a) / n_a, sum(group_b) / n_b
        std_a = math.sqrt(sum((x - mean_a) ** 2 for x in group_a) / (n_a - 1))
        delta = (mean_b - mean_a) / std_a if std_a > 0 else 0.0
        abs_d = abs(delta)
        interp = "negligible" if abs_d < 0.2 else "small" if abs_d < 0.5 else "medium" if abs_d < 0.8 else "large"
        return EffectSizeResult("Glass's delta", delta, interp, abs_d >= 0.2)

    @staticmethod
    def hedges_g(group_a: List[float], group_b: List[float]) -> EffectSizeResult:
        d_res = EffectSizeCalculator.cohens_d(group_a, group_b)
        df = len(group_a) + len(group_b) - 2
        correction = 1 - 3 / (4 * df - 1) if df > 0 else 1.0
        g = d_res.value * correction
        abs_g = abs(g)
        interp = "negligible" if abs_g < 0.2 else "small" if abs_g < 0.5 else "medium" if abs_g < 0.8 else "large"
        return EffectSizeResult("Hedges' g", g, interp, abs_g >= 0.2)


class StatisticalTests:
    """Statistical hypothesis testing methods."""

    @staticmethod
    def _normal_cdf(z: float) -> float:
        return 0.5 * (1 + math.erf(z / math.sqrt(2)))

    @staticmethod
    def _t_p_value(t: float, df: float) -> float:
        x = df / (df + t ** 2)
        if x >= 1.0 or x <= 0.0:
            return 1.0 if x >= 1.0 else 0.0
        a = df / 2
        lbeta = math.lgamma(a) + math.lgamma(0.5) - math.lgamma(a + 0.5)
        front = math.exp(math.log(x) * a + math.log(1 - x) * 0.5 - lbeta) / a
        f, c, d = 1.0, 1.0, 1.0
        for i in range(100):
            m = i // 2 + 1
            if i > 0:
                if i % 2 == 0:
                    d = 1.0 + (m * 0.5 * x) / ((a + 2 * m - 2) * (a + 2 * m - 1))
                else:
                    d = 1.0 - ((a + m - 1) * (a + 0.5 + m - 1) * x) / ((a + 2 * m - 2) * (a + 2 * m - 1))
                if abs(d) < 1e-30:
                    d = 1e-30
                d = 1.0 / d
            c = 1.0 + (m * 0.5 * x) / ((a + 2 * m - 2) * (a + 2 * m - 1))
            if abs(c) < 1e-30:
                c = 1e-30
            f *= d * c
            if i > 5 and abs(d * c - 1.0) < 1e-10:
                break
        result = front * (f - 1.0) + 1.0
        return max(0.0, min(1.0, result))

    @staticmethod
    def _estimate_power(effect_size: float, n_a: int, n_b: int, alpha: float) -> float:
        if n_a < 2 or n_b < 2:
            return 0.0
        se = math.sqrt(1 / n_a + 1 / n_b)
        ncp = abs(effect_size) / se
        z_alpha = 1.96 if alpha == 0.05 else 2.576 if alpha == 0.01 else 1.645
        return max(0.0, min(1.0, 1 - StatisticalTests._normal_cdf(z_alpha - ncp)))

    @staticmethod
    def welch_t_test(group_a: List[float], group_b: List[float], alpha: float = 0.05) -> StatisticalTest:
        n_a, n_b = len(group_a), len(group_b)
        if n_a < 2 or n_b < 2:
            return StatisticalTest("Welch's t-test", 0.0, 1.0, False, 1 - alpha, 0.0, "Cohen's d", 0.0, "Insufficient data")

        mean_a, mean_b = sum(group_a) / n_a, sum(group_b) / n_b
        var_a = sum((x - mean_a) ** 2 for x in group_a) / (n_a - 1)
        var_b = sum((x - mean_b) ** 2 for x in group_b) / (n_b - 1)
        se_a, se_b = var_a / n_a, var_b / n_b
        se_diff = math.sqrt(se_a + se_b)
        t_stat = (mean_b - mean_a) / se_diff if se_diff > 0 else 0.0
        df = (se_a + se_b) ** 2 / ((se_a ** 2 / (n_a - 1)) + (se_b ** 2 / (n_b - 1)))
        p_value = StatisticalTests._t_p_value(abs(t_stat), df)
        significant = p_value < alpha
        effect = EffectSizeCalculator.cohens_d(group_a, group_b)
        power = StatisticalTests._estimate_power(abs(effect.value), n_a, n_b, alpha)

        if significant:
            direction = "improved" if mean_b > mean_a else "decreased"
            interp = f"Significant {direction} (p={p_value:.4f}, effect: {effect.interpretation})"
        else:
            interp = f"No significant difference (p={p_value:.4f})"

        return StatisticalTest("Welch's t-test", t_stat, p_value, significant, 1 - alpha, effect.value, "Cohen's d", power, interp)

    @staticmethod
    def mann_whitney_u(group_a: List[float], group_b: List[float], alpha: float = 0.05) -> StatisticalTest:
        n_a, n_b = len(group_a), len(group_b)
        if n_a < 2 or n_b < 2:
            return StatisticalTest("Mann-Whitney U", 0.0, 1.0, False, 1 - alpha, 0.0, "rank-biserial r", 0.0, "Insufficient data")

        combined = [(v, "a") for v in group_a] + [(v, "b") for v in group_b]
        combined.sort(key=lambda x: x[0])
        ranks = {}
        i = 0
        while i < len(combined):
            j = i
            while j < len(combined) and combined[j][0] == combined[i][0]:
                j += 1
            avg_rank = (i + j + 1) / 2
            for k in range(i, j):
                ranks[k] = avg_rank
            i = j

        rank_a = sum(ranks[k] for k in range(len(combined)) if combined[k][1] == "a")
        u_a = rank_a - n_a * (n_a + 1) / 2
        u_b = (n_a * n_b) - u_a
        u_stat = min(u_a, u_b)

        mean_u = n_a * n_b / 2
        std_u = math.sqrt(n_a * n_b * (n_a + n_b + 1) / 12)
        z = (u_stat - mean_u) / std_u if std_u > 0 else 0.0
        p_value = 2 * StatisticalTests._normal_cdf(-abs(z))
        significant = p_value < alpha
        r = 1 - (2 * u_stat) / (n_a * n_b) if (n_a * n_b) > 0 else 0.0

        interp = f"Significant (U={u_stat:.1f}, p={p_value:.4f})" if significant else f"No significant difference (U={u_stat:.1f}, p={p_value:.4f})"
        return StatisticalTest("Mann-Whitney U", u_stat, p_value, significant, 1 - alpha, r, "rank-biserial r", 0.0, interp)

    @staticmethod
    def bootstrap_test(group_a: List[float], group_b: List[float], n_bootstrap: int = 10000, alpha: float = 0.05) -> StatisticalTest:
        import random
        n_a, n_b = len(group_a), len(group_b)
        if n_a < 2 or n_b < 2:
            return StatisticalTest("Bootstrap test", 0.0, 1.0, False, 1 - alpha, 0.0, "mean difference", 0.0, "Insufficient data")

        observed_diff = sum(group_b) / n_b - sum(group_a) / n_a
        combined = group_a + group_b
        n_total = len(combined)
        count_extreme = 0
        rng = random.Random(42)
        for _ in range(n_bootstrap):
            indices = [rng.randint(0, n_total - 1) for _ in range(n_total)]
            boot_a = [combined[i] for i in indices[:n_a]]
            boot_b = [combined[i] for i in indices[n_a:]]
            if abs(sum(boot_b) / len(boot_b) - sum(boot_a) / len(boot_a)) >= abs(observed_diff):
                count_extreme += 1
        p_value = count_extreme / n_bootstrap
        significant = p_value < alpha
        effect = EffectSizeCalculator.cohens_d(group_a, group_b)
        interp = f"Significant (p={p_value:.4f}, diff={observed_diff:.4f})" if significant else f"No significant difference (p={p_value:.4f})"
        return StatisticalTest("Bootstrap test", observed_diff, p_value, significant, 1 - alpha, effect.value, "Cohen's d", 0.0, interp)


class PowerAnalyzer:
    """Statistical power analysis for evaluation planning."""

    @staticmethod
    def required_sample_size(effect_size: float, alpha: float = 0.05, power: float = 0.8) -> int:
        if effect_size <= 0:
            return 0
        z_a = 1.96 if alpha == 0.05 else 2.576 if alpha == 0.01 else 1.645
        z_b = 0.842 if power == 0.8 else 1.282 if power == 0.9 else 0.524
        return max(2, int(math.ceil(((z_a + z_b) / effect_size) ** 2 * 2)))

    @staticmethod
    def achieved_power(effect_size: float, sample_size: int, alpha: float = 0.05) -> PowerAnalysisResult:
        n = max(2, sample_size)
        se = math.sqrt(2 / n)
        ncp = abs(effect_size) / se
        z_a = 1.96 if alpha == 0.05 else 2.576 if alpha == 0.01 else 1.645
        achieved = max(0.0, min(1.0, 1 - StatisticalTests._normal_cdf(z_a - ncp)))
        req_n = PowerAnalyzer.required_sample_size(effect_size, alpha, 0.8)
        interp = "Adequate power" if achieved >= 0.8 else "Moderate power" if achieved >= 0.5 else "Low power"
        return PowerAnalysisResult(n, effect_size, alpha, 0.8, achieved, req_n, interp)


class EvalComparator:
    """
    Compare evaluation results across versions with statistical rigor.
    """

    def __init__(self, significance_level: float = 0.05, min_effect_size: float = 0.2, test_method: str = "welch") -> None:
        self.significance_level = significance_level
        self.min_effect_size = min_effect_size
        self.test_method = test_method
        self.effect_calc = EffectSizeCalculator()
        self.stat_tests = StatisticalTests()
        self.power_analyzer = PowerAnalyzer()
        self._cache: Dict[str, VersionComparison] = {}

    def compare_versions(
        self, scores_a: Dict[str, List[float]], scores_b: Dict[str, List[float]],
        version_a: str = "A", version_b: str = "B",
    ) -> VersionComparison:
        metric_comparisons, improvements, regressions, unchanged = {}, [], [], []
        all_metrics = set(scores_a.keys()) | set(scores_b.keys())

        for metric in all_metrics:
            ga, gb = scores_a.get(metric, []), scores_b.get(metric, [])
            mc = self._compare_metric(metric, ga, gb)
            metric_comparisons[metric] = mc
            if mc.better == version_b:
                improvements.append(metric)
            elif mc.better == version_a:
                regressions.append(metric)
            else:
                unchanged.append(metric)

        all_a, all_b = [], []
        for m in all_metrics:
            all_a.extend(scores_a.get(m, []))
            all_b.extend(scores_b.get(m, []))

        overall_test = self._run_test(all_a, all_b) if all_a and all_b else None
        overall_change = (sum(all_b) / len(all_b) - sum(all_a) / len(all_a)) if all_a and all_b else 0.0

        summary = self._summary(version_a, version_b, improvements, regressions, unchanged, overall_change)
        rec = self._recommendation(improvements, regressions, overall_test)

        comparison = VersionComparison(
            version_a=version_a, version_b=version_b, metric_comparisons=metric_comparisons,
            overall_change=overall_change, overall_significance=overall_test,
            improvements=improvements, regressions=regressions, unchanged=unchanged,
            summary=summary, recommendation=rec,
        )
        self._cache[f"{version_a}:{version_b}"] = comparison
        return comparison

    def _compare_metric(self, name: str, ga: List[float], gb: List[float]) -> MetricComparison:
        if not ga or not gb:
            va = sum(ga) / len(ga) if ga else 0.0
            vb = sum(gb) / len(gb) if gb else 0.0
            return MetricComparison(name, va, vb, 0.0, 0.0, interpretation="Insufficient data")

        va, vb = sum(ga) / len(ga), sum(gb) / len(gb)
        diff = vb - va
        rel = diff / va if va != 0 else 0.0
        test = self._run_test(ga, gb)
        better = "B" if (test.significant and abs(test.effect_size) >= self.min_effect_size and diff > 0) else (
            "A" if (test.significant and abs(test.effect_size) >= self.min_effect_size and diff < 0) else ""
        )
        direction = "improved" if diff > 0 else "decreased" if diff < 0 else "unchanged"
        interp = f"{name}: {direction} by {abs(diff):.4f} ({abs(rel)*100:.1f}%)"
        return MetricComparison(name, va, vb, diff, rel, test, interp, better)

    def _run_test(self, ga: List[float], gb: List[float]) -> StatisticalTest:
        if self.test_method == "mann_whitney":
            return self.stat_tests.mann_whitney_u(ga, gb, self.significance_level)
        elif self.test_method == "bootstrap":
            return self.stat_tests.bootstrap_test(ga, gb, alpha=self.significance_level)
        return self.stat_tests.welch_t_test(ga, gb, self.significance_level)

    def _summary(self, va, vb, imp, reg, unchanged, change) -> str:
        parts = []
        if change > 0.01:
            parts.append(f"Version {vb} improves overall by {change:+.4f}")
        elif change < -0.01:
            parts.append(f"Version {vb} regresses overall by {change:+.4f}")
        else:
            parts.append(f"Versions {va} and {vb} perform similarly")
        if imp:
            parts.append(f"Improved: {', '.join(imp)}")
        if reg:
            parts.append(f"Regressed: {', '.join(reg)}")
        return ". ".join(parts) + "."

    def _recommendation(self, imp, reg, test) -> str:
        if not imp and not reg:
            return "No significant changes. Both versions are comparable."
        if reg and not imp:
            return f"Do not deploy. Regressions in {', '.join(reg)}."
        if imp and not reg:
            return f"Deploy. Improvements in {', '.join(imp)} with no regressions."
        if len(imp) > len(reg):
            return f"Consider deploying. {len(imp)} improvements vs {len(reg)} regressions. Review severity."
        return f"Do not deploy. {len(reg)} regressions vs {len(imp)} improvements."

    def calculate_effect_sizes(self, scores_a: Dict[str, List[float]], scores_b: Dict[str, List[float]]) -> Dict[str, Dict[str, EffectSizeResult]]:
        results = {}
        for metric in set(scores_a.keys()) | set(scores_b.keys()):
            ga, gb = scores_a.get(metric, []), scores_b.get(metric, [])
            if ga and gb:
                results[metric] = {
                    "cohens_d": self.effect_calc.cohens_d(ga, gb),
                    "glass_delta": self.effect_calc.glass_delta(ga, gb),
                    "hedges_g": self.effect_calc.hedges_g(ga, gb),
                }
        return results

    def power_analysis(self, scores_a: Dict[str, List[float]], scores_b: Dict[str, List[float]]) -> Dict[str, PowerAnalysisResult]:
        results = {}
        for metric in set(scores_a.keys()) | set(scores_b.keys()):
            ga, gb = scores_a.get(metric, []), scores_b.get(metric, [])
            if ga and gb:
                effect = self.effect_calc.cohens_d(ga, gb)
                results[metric] = self.power_analyzer.achieved_power(abs(effect.value), min(len(ga), len(gb)), self.significance_level)
        return results

    def get_cached_comparison(self, va: str, vb: str) -> Optional[VersionComparison]:
        return self._cache.get(f"{va}:{vb}")

    def to_markdown(self, comparison: VersionComparison) -> str:
        lines = [
            f"# Comparison: {comparison.version_a} vs {comparison.version_b}",
            "", "## Summary", comparison.summary, "", "## Recommendation", comparison.recommendation,
            "", "## Metric Details", "",
            "| Metric | A | B | Change | Sig | Better |",
            "|--------|---|---|--------|-----|--------|",
        ]
        for name, mc in comparison.metric_comparisons.items():
            sig = "Yes" if (mc.statistical_test and mc.statistical_test.significant) else "No"
            lines.append(f"| {name} | {mc.value_a:.4f} | {mc.value_b:.4f} | {mc.difference:+.4f} | {sig} | {mc.better or '-'} |")
        if comparison.overall_significance:
            t = comparison.overall_significance
            lines.extend(["", "## Statistical Test", f"- {t.test_name}: stat={t.statistic:.4f}, p={t.p_value:.4f}", f"- Effect: {t.effect_size:.4f} ({t.effect_size_name})", f"- {t.interpretation}"])
        return "\n".join(lines)
