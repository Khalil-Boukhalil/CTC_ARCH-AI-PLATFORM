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


def _serialize_model(model):
    result = deepcopy(model)
    result["model_identifiers"] = sorted(result["model_identifiers"])
    result["providers"] = sorted(result["providers"])
    result["cost"] = float(result["cost"])
    return result


def build_model_usage(users, usage_rows):
    """Join successful LiteLLM model aggregates to current Open WebUI users."""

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

    for row in usage_rows:
        # The SQL query already filters failures. This defensive check keeps the
        # final-model invariant intact for tests and alternative data sources.
        if row.get("status") not in (None, "success"):
            continue

        user = user_results.get(row.get("user_id"))
        if user is None:
            # Do not expose removed, synthetic, or otherwise unmatched identities
            # as current employees in the company dashboard.
            continue

        model_name = row.get("model") or "unknown-model"
        user_model = user["models"].setdefault(model_name, _new_model(model_name))
        overall_model = overall_models.setdefault(model_name, _new_model(model_name))

        for model in (user_model, overall_model):
            _add_metrics(model, row)
            if row.get("model_identifier"):
                model["model_identifiers"].add(row["model_identifier"])
            if row.get("provider"):
                model["providers"].add(row["provider"])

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

    return {"models": models, "users": serialized_users, "totals": totals}
