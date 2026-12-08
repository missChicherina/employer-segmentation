"""Профили сохраненных сегментов. Не изменяет исходные данные."""
from collections import Counter
from statistics import mean, median


SEGMENT_ORDER = ("S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA")


def build_profiles(employers):
    """Агрегирует данные без подключения к базе для воспроизводимого тестирования."""
    if not isinstance(employers, list):
        raise ValueError("Ожидается список организаций.")

    results = []
    for segment in SEGMENT_ORDER:
        members = [item for item in employers if item.get("segment") == segment]
        positive = [item["employee_count"] for item in members
                    if item.get("employee_count") is not None and item["employee_count"] > 0]
        region = Counter(item.get("region_code") or "Не указан" for item in members)
        activity = Counter(item.get("okved_class") or "Не указан" for item in members)
        categories = Counter(item.get("sme_category") or "Не указана" for item in members)
        known_region = sum(bool(item.get("region_code")) for item in members)
        known_activity = sum(bool(item.get("okved_class")) for item in members)

        results.append({
            "segment": segment,
            "count": len(members),
            "share_percent": round(100 * len(members) / len(employers), 2) if employers else 0,
            "known_headcount": sum(item.get("employee_count") is not None for item in members),
            "positive_headcount": len(positive),
            "total_positive_headcount": sum(positive),
            "mean_positive_headcount": round(mean(positive), 2) if positive else None,
            "median_positive_headcount": median(positive) if positive else None,
            "min_positive_headcount": min(positive) if positive else None,
            "max_positive_headcount": max(positive) if positive else None,
            "known_region": known_region,
            "known_okved": known_activity,
            "sme_categories": dict(sorted(categories.items())),
            "top_regions": [{"code": k, "count": v} for k,v in sorted(region.items(), key=lambda x:(-x[1],x[0]))[:5]],
            "top_okved_classes": [{"code": k, "count": v} for k,v in sorted(activity.items(), key=lambda x:(-x[1],x[0]))[:5]],
        })
    return results


def get_run_profiles(run_id: int):
    """Использует тот же срез данных, что и действующая аналитика."""
    from services.analytics_service import build_rules_analytics
    analytics = build_rules_analytics(run_id)
    profiles = build_profiles(analytics["employers"])
    return {
        "run_id": analytics["run_id"],
        "batch_id": analytics["batch_id"],
        "snapshot_date": analytics["snapshot_date"],
        "source_name": analytics["source_name"],
        "total": analytics["total"],
        "profiles": profiles,
    }
