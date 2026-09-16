from copy import deepcopy


METRIC_FIELDS = ("requests", "input_tokens", "output_tokens", "total_tokens", "cost")


def _empty_metrics():
    return {
        "requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost": 0.0,
    }


def _add_metrics(target, source):
    for field in METRIC_FIELDS:
        target[field] += source.get(field, 0)


def _new_model(model):
    return {
        "model": model,
        "model_identifiers": set(),
        "providers": set(),
        **_empty_metrics(),
    }


def _new_provider(provider):
    return {
        "provider": provider,
        "models": set(),
        **_empty_metrics(),
    }


def _serialize_model(model):
    result = deepcopy(model)
    result["model_identifiers"] = sorted(result["model_identifiers"])
    result["providers"] = sorted(result["providers"])
    result["cost"] = float(result["cost"])
    return result


def _serialize_provider(provider):
    result = deepcopy(provider)
    result["models"] = sorted(result["models"])
    result["cost"] = float(result["cost"])
    return result


def build_model_usage(users, usage_rows):
    """Build gateway-wide model/provider totals plus current-employee detail.

    Gateway totals include every successful LiteLLM spend row, including
    benchmark/system traffic without a current Open WebUI user. Employee totals
    remain limited to current users so unattributed traffic is never assigned to
    a person.
    """

    user_results = {
        user["id"]: {
            "user_id": user["id"],
            "name": user.get("name"),
            "email": user.get("email"),
            "role": user.get("role"),
            **_empty_metrics(),
            "models": {},
        }
        for user in users
    }
    overall_models = {}
    overall_providers = {}

    for row in usage_rows:
        # The SQL query already filters failures. This defensive check keeps the
        # final-model invariant intact for tests and alternative data sources.
        if row.get("status") not in (None, "success"):
            continue

        model_name = row.get("model") or "unknown-model"
        overall_model = overall_models.setdefault(model_name, _new_model(model_name))
        provider_name = row.get("provider") or "unattributed"
        overall_provider = overall_providers.setdefault(
            provider_name, _new_provider(provider_name)
        )

        _add_metrics(overall_model, row)
        if row.get("model_identifier"):
            overall_model["model_identifiers"].add(row["model_identifier"])
        if row.get("provider"):
            overall_model["providers"].add(row["provider"])

        _add_metrics(overall_provider, row)
        overall_provider["models"].add(model_name)

        user = user_results.get(row.get("user_id"))
        if user is None:
            # Preserve gateway spend without attributing benchmark, system, deleted,
            # or otherwise unmatched usage to a current employee.
            continue

        user_model = user["models"].setdefault(model_name, _new_model(model_name))
        _add_metrics(user_model, row)
        if row.get("model_identifier"):
            user_model["model_identifiers"].add(row["model_identifier"])
        if row.get("provider"):
            user_model["providers"].add(row["provider"])

        _add_metrics(user, row)

    models = [_serialize_model(model) for model in overall_models.values()]
    models.sort(key=lambda item: (-item["requests"], item["model"]))
    total_requests = sum(model["requests"] for model in models)
    for model in models:
        model["request_percentage"] = (
            model["requests"] * 100 / total_requests
            if total_requests
            else 0.0
        )

    providers = [
        _serialize_provider(provider) for provider in overall_providers.values()
    ]
    providers.sort(key=lambda item: (-item["requests"], item["provider"]))

    serialized_users = []
    for user in user_results.values():
        user_models = [_serialize_model(model) for model in user.pop("models").values()]
        user_models.sort(key=lambda item: (-item["requests"], item["model"]))
        user["models"] = user_models
        user["cost"] = float(user["cost"])
        user["most_used_model"] = user_models[0]["model"] if user_models else None
        serialized_users.append(user)

    serialized_users.sort(
        key=lambda item: (
            (item.get("name") or item.get("email") or "").casefold(),
            item["user_id"],
        )
    )

    totals = _empty_metrics()
    for model in models:
        _add_metrics(totals, model)
    totals["cost"] = float(totals["cost"])
    totals["users"] = len(serialized_users)
    totals["models"] = len(models)

    return {
        "models": models,
        "providers": providers,
        "users": serialized_users,
        "totals": totals,
    }
