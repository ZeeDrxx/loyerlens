import pandas as pd
import pandera.errors
import pytest

from loyer.common import FEATURES
from loyer.data import RAW_SCHEMA, build_features, clean, clean_schema


def raw_rows(frame):
    raw = frame.copy()
    raw["category"], raw["price_type"], raw["currency"] = "housing/rent/apartment", "Monthly", "USD"
    return raw


def test_features_have_expected_columns_and_no_leakage(frame):
    X = build_features(frame)
    assert list(X.columns) == FEATURES
    assert "price" not in X and "price_display" not in X
    assert X["n_amenities"].max() <= 5


def test_amenity_and_pet_parsing():
    row = pd.DataFrame([{"square_feet": 700, "bedrooms": 1, "bathrooms": 1, "latitude": 40, "longitude": -75,
                         "state": "PA", "amenities": "Pool,Gym,Washer Dryer", "pets_allowed": "Cats,Dogs",
                         "has_photo": "Thumbnail", "fee": "Yes", "time": 1568000000}])
    X = build_features(row).iloc[0]
    assert X["amen_pool"] == X["amen_gym"] == X["amen_washer_dryer"] == 1
    assert X["amen_parking"] == 0 and X["n_amenities"] == 3
    assert X["pets_cats"] == X["pets_dogs"] == X["has_photo_thumb"] == X["fee_yes"] == 1


def test_clean_drops_out_of_scope_and_absurd_rows(frame):
    raw = raw_rows(frame.head(200))
    raw.loc[0, "price_type"] = "Weekly"
    raw.loc[1, "price"] = 50          # trop bas
    raw.loc[2, "square_feet"] = 90000  # surface absurde
    raw.loc[3, "latitude"] = None
    raw = pd.concat([raw, raw.iloc[[10]]])  # doublon exact
    df, steps = clean(raw)
    assert len(df) == 200 - 4
    assert steps["brut"] == 201
    clean_schema().validate(df)


def test_clean_schema_rejects_unknown_state(frame):
    bad = frame.head(5).copy()
    bad.loc[bad.index[0], "state"] = "ZZ"
    with pytest.raises(pandera.errors.SchemaError):
        clean_schema().validate(bad)


def test_raw_schema_rejects_invalid_timestamp(frame):
    raw = raw_rows(frame.head(3))
    raw.loc[raw.index[0], "time"] = -1
    with pytest.raises(pandera.errors.SchemaError):
        RAW_SCHEMA.validate(raw)
