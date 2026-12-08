"""Inference service for GreenhouseGuard environmental classification.

Loads the trained Scikit-learn RandomForestClassifier once, validates incoming
sensor readings in the exact training feature order, and maps predicted labels
to actuator commands per the GreenhouseGuard handoff specification.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping

import joblib
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_PATH = REPO_ROOT / "machine_learning" / "greenhouse_model.pkl"
DEFAULT_METADATA_PATH = (
    REPO_ROOT / "machine_learning" / "evaluation" / "model_metadata.json"
)

# Exact feature order required across dataset, training, and live inference.
FEATURE_ORDER: tuple[str, ...] = (
    "temperature",
    "humidity",
    "soil_moisture",
    "light",
)

# Approved Version 1 environmental classes (exact spelling & case).
VALID_CLASSES: tuple[str, ...] = (
    "Optimal",
    "Heat_Stress",
    "Water_Stress",
    "Low_Light",
    "Multiple_Stress",
    "Overwatered",
    "Soil_Out_Of_Pot",
)

# Model-driven actuator response map (Section 13 of project handoff).
ACTUATOR_RESPONSE_MAP: dict[str, dict[str, str]] = {
    "Optimal": {
        "ventilation": "NORMAL",
        "pump": "OFF",
        "dashboard_status": "Optimal status",
    },
    "Heat_Stress": {
        "ventilation": "OPEN",
        "pump": "OFF",
        "dashboard_status": "Heat warning",
    },
    "Water_Stress": {
        "ventilation": "NORMAL",
        "pump": "ON",
        "dashboard_status": "Water warning",
    },
    "Low_Light": {
        "ventilation": "NORMAL",
        "pump": "OFF",
        "dashboard_status": "Low-light warning",
    },
    "Multiple_Stress": {
        "ventilation": "OPEN",
        "pump": "ON",
        "dashboard_status": "Combined stress warning",
    },
    "Overwatered": {
        "ventilation": "OPEN",
        "pump": "OFF",
        "dashboard_status": "Overwatered warning",
    },
    "Soil_Out_Of_Pot": {
        "ventilation": "NORMAL",
        "pump": "OFF",
        "dashboard_status": "Soil sensor out of pot",
    },
}

SAFE_DEFAULT_ACTUATOR: dict[str, str] = {
    "ventilation": "NORMAL",
    "pump": "OFF",
    "dashboard_status": "Safe fallback",
}

# Sanity bounds for sensor values to reject corrupted/impossible readings.
SENSOR_BOUNDS: dict[str, tuple[float, float]] = {
    "temperature": (-20.0, 80.0),
    "humidity": (0.0, 100.0),
    "soil_moisture": (0.0, 4095.0),
    "light": (0.0, 100000.0),
}


class SensorValidationError(ValueError):
    """Raised when an incoming sensor payload is missing or invalid."""


class GreenhousePredictor:
    """Loads the trained Random Forest model and performs single-sample inference."""

    def __init__(
        self,
        model_path: str | Path = DEFAULT_MODEL_PATH,
        metadata_path: str | Path | None = DEFAULT_METADATA_PATH,
    ) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.exists() or self.model_path.stat().st_size == 0:
            raise FileNotFoundError(
                f"Trained model file not found or empty: {self.model_path}. "
                "Train and export the model from machine_learning/training.ipynb first."
            )

        self.model = joblib.load(self.model_path)
        self.model_version = "unknown"

        if hasattr(self.model, "feature_names_in_"):
            loaded_features = tuple(str(f) for f in self.model.feature_names_in_)
            if loaded_features != FEATURE_ORDER:
                raise ValueError(
                    f"Model feature order {loaded_features} does not match "
                    f"expected order {FEATURE_ORDER}."
                )

        if metadata_path is not None:
            meta_file = Path(metadata_path)
            if meta_file.exists() and meta_file.stat().st_size > 0:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                self.model_version = str(meta.get("model_version", "unknown"))
                meta_features = tuple(meta.get("feature_order", ()))
                if meta_features and meta_features != FEATURE_ORDER:
                    raise ValueError(
                        f"Metadata feature order {meta_features} does not match "
                        f"expected order {FEATURE_ORDER}."
                    )

    @staticmethod
    def validate_and_extract_features(payload: Mapping[str, Any]) -> pd.DataFrame:
        """Validate required sensor fields and build a DataFrame in exact feature order."""
        if not isinstance(payload, Mapping):
            raise SensorValidationError("Sensor payload must be a JSON object/mapping.")

        missing = [feat for feat in FEATURE_ORDER if feat not in payload]
        if missing:
            raise SensorValidationError(f"Missing required sensor fields: {missing}")

        row: dict[str, float] = {}
        for feat in FEATURE_ORDER:
            raw_val = payload[feat]
            if raw_val is None or isinstance(raw_val, bool):
                raise SensorValidationError(
                    f"Invalid value for '{feat}': {raw_val!r}"
                )
            try:
                val = float(raw_val)
            except (TypeError, ValueError) as exc:
                raise SensorValidationError(
                    f"Non-numeric value for '{feat}': {raw_val!r}"
                ) from exc

            if not math.isfinite(val):
                raise SensorValidationError(f"Non-finite value for '{feat}': {val}")

            low, high = SENSOR_BOUNDS[feat]
            if val < low or val > high:
                raise SensorValidationError(
                    f"Sensor '{feat}'={val} outside valid bounds [{low}, {high}]."
                )
            row[feat] = val

        return pd.DataFrame([row], columns=list(FEATURE_ORDER))

    def predict(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Run ML prediction on validated sensor data and map to actuator state."""
        features_df = self.validate_and_extract_features(payload)
        predicted_label = str(self.model.predict(features_df)[0])

        if predicted_label not in ACTUATOR_RESPONSE_MAP:
            raise ValueError(
                f"Model returned unexpected class label: {predicted_label!r}"
            )

        probabilities: dict[str, float] = {}
        confidence: float | None = None
        if hasattr(self.model, "predict_proba"):
            probs = self.model.predict_proba(features_df)[0]
            classes = [str(c) for c in self.model.classes_]
            probabilities = {
                cls: round(float(prob), 4) for cls, prob in zip(classes, probs)
            }
            confidence = round(float(max(probs)), 4)

        actuator = ACTUATOR_RESPONSE_MAP[predicted_label]
        return {
            "prediction": predicted_label,
            "confidence": confidence,
            "probabilities": probabilities,
            "ventilation": actuator["ventilation"],
            "pump": actuator["pump"],
            "dashboard_status": actuator["dashboard_status"],
            "model_version": self.model_version,
        }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run a single GreenhouseGuard inference test.")
    parser.add_argument("--temperature", type=float, required=True)
    parser.add_argument("--humidity", type=float, required=True)
    parser.add_argument("--soil-moisture", type=float, required=True)
    parser.add_argument("--light", type=float, required=True)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    args = parser.parse_args()

    predictor = GreenhousePredictor(model_path=args.model)
    sample = {
        "temperature": args.temperature,
        "humidity": args.humidity,
        "soil_moisture": args.soil_moisture,
        "light": args.light,
    }
    print(json.dumps(predictor.predict(sample), indent=2))
