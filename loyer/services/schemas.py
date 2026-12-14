"""Contrats d'entrée/sortie Pydantic : toute saisie invalide renvoie une erreur 422."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from ..data import US_STATES

AMENITIES = ["AC", "Alarm", "Basketball", "Cable or Satellite", "Clubhouse", "Dishwasher", "Doorman", "Elevator",
             "Fireplace", "Garbage Disposal", "Gated", "Golf", "Gym", "Hot Tub", "Internet Access", "Luxury",
             "Parking", "Patio/Deck", "Playground", "Pool", "Refrigerator", "Storage", "TV", "Tennis", "View",
             "Washer Dryer", "Wood Floors"]


class Register(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    consentement: bool = Field(description="Accord pour conserver les estimations (RGPD / loi 09-08)")

    @field_validator("consentement")
    @classmethod
    def must_consent(cls, v):
        if not v:
            raise ValueError("Le consentement est requis pour créer un compte")
        return v


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(max_length=128)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str


class EstimationIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, json_schema_extra={"example": {
        "square_feet": 850, "bedrooms": 2, "bathrooms": 1, "latitude": 47.6062, "longitude": -122.3321,
        "cityname": "Seattle", "state": "WA", "amenities": ["Parking", "Dishwasher", "Gym"],
        "pets_allowed": ["Cats"], "has_photo": "Yes", "fee": False}})
    square_feet: float = Field(ge=100, le=10000, description="Surface en pieds carrés")
    bedrooms: int = Field(ge=0, le=10)
    bathrooms: float = Field(ge=0.5, le=10, multiple_of=0.5)
    latitude: float = Field(ge=18, le=72)
    longitude: float = Field(ge=-170, le=-60)
    cityname: str = Field(min_length=1, max_length=80)
    state: str = Field(min_length=2, max_length=2)
    amenities: list[Literal[tuple(AMENITIES)]] = Field(default_factory=list, max_length=len(AMENITIES))
    pets_allowed: list[Literal["Cats", "Dogs"]] = Field(default_factory=list, max_length=2)
    has_photo: Literal["Yes", "Thumbnail", "No"] = "Yes"
    fee: bool = False

    @field_validator("state")
    @classmethod
    def known_state(cls, v):
        v = v.upper()
        if v not in US_STATES:
            raise ValueError("Code d'État américain inconnu")
        return v

    def to_payload(self, timestamp):
        return {"square_feet": self.square_feet, "bedrooms": float(self.bedrooms), "bathrooms": self.bathrooms,
                "latitude": self.latitude, "longitude": self.longitude, "cityname": self.cityname.strip(),
                "state": self.state, "amenities": ",".join(sorted(set(self.amenities))),
                "pets_allowed": ",".join(sorted(set(self.pets_allowed))) or "None",
                "has_photo": self.has_photo, "fee": "Yes" if self.fee else "No", "time": int(timestamp)}


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    loyer_reel: float = Field(gt=50, le=50000, description="Loyer mensuel réellement constaté (USD)")
    commentaire: str | None = Field(default=None, max_length=500)


class RoleIn(BaseModel):
    role: Literal["utilisateur", "analyste", "admin"]


class EstimationOut(BaseModel):
    id: str
    created_at: datetime
    model_version: str
    zone: str
    inputs: dict
    loyer_estime: float
    intervalle_80: list[float]
    fiabilite: str
    details: dict
    loyer_reel: float | None = None
