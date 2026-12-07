"""Interface Streamlit de LoyerLens : connexion, estimation, résultat, historique, vue analyste."""
import os

import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

API = os.getenv("API_URL", "http://localhost:8000")
AMENITIES = ["AC", "Dishwasher", "Elevator", "Gym", "Parking", "Patio/Deck", "Pool", "Refrigerator",
             "Washer Dryer", "Wood Floors", "Storage", "Internet Access", "Cable or Satellite", "Fireplace"]
CITIES = {  # positions pratiques pour la démonstration ; l'utilisateur peut saisir ses coordonnées
    "Seattle, WA": (47.6062, -122.3321), "Austin, TX": (30.2672, -97.7431), "Chicago, IL": (41.8781, -87.6298),
    "Denver, CO": (39.7392, -104.9903), "Atlanta, GA": (33.749, -84.388), "Boston, MA": (42.3601, -71.0589),
    "Los Angeles, CA": (34.0522, -118.2437), "Miami, FL": (25.7617, -80.1918),
}
COLORS = {"fiable": "green", "prudence": "orange", "hors domaine": "red"}

st.set_page_config(page_title="LoyerLens", page_icon="🏠", layout="wide")


def call(method, path, **kw):
    headers = {"Authorization": f"Bearer {st.session_state.token}"} if st.session_state.get("token") else {}
    try:
        r = requests.request(method, API + path, headers=headers, timeout=15, **kw)
    except requests.RequestException as exc:
        st.error(f"API injoignable : {exc}")
        return None
    if r.status_code == 401 and st.session_state.get("token"):
        st.session_state.clear()
        st.warning("Session expirée, reconnectez-vous.")
        return None
    if r.status_code >= 400:
        detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
        st.error(f"Erreur {r.status_code} : {detail}")
        return None
    return r.json() if r.content else {}


def login_page():
    st.title("🏠 LoyerLens")
    st.caption("Estimer un loyer, le comparer à des biens proches et comprendre l'estimation.")
    tab_in, tab_up = st.tabs(["Connexion", "Créer un compte"])
    with tab_in, st.form("login"):
        email = st.text_input("E-mail")
        pwd = st.text_input("Mot de passe", type="password")
        if st.form_submit_button("Se connecter", type="primary"):
            res = call("post", "/api/v1/auth/login", json={"email": email, "password": pwd})
            if res:
                st.session_state.token, st.session_state.role, st.session_state.email = res["access_token"], res["role"], email
                st.rerun()
    with tab_up, st.form("register"):
        email = st.text_input("E-mail ", key="r_email")
        pwd = st.text_input("Mot de passe (10 caractères min.)", type="password", key="r_pwd")
        ok = st.checkbox("J'accepte que mes estimations soient conservées pour l'historique et l'amélioration du modèle. "
                         "Je peux supprimer mon compte à tout moment.")
        if st.form_submit_button("Créer le compte"):
            if call("post", "/api/v1/auth/register", json={"email": email, "password": pwd, "consentement": ok}):
                st.success("Compte créé, vous pouvez vous connecter.")


def result_view(e):
    lo, hi = e["intervalle_80"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Loyer estimé", f"{e['loyer_estime']:,.0f} $ / mois")
    c2.metric("Intervalle à 80 %", f"{lo:,.0f} – {hi:,.0f} $")
    c3.metric("Référence prix/pi² de la zone", f"{e['details']['reference_prix_m2']:,.0f} $")
    level = e["fiabilite"]
    msg = {"fiable": st.success, "prudence": st.warning, "hors domaine": st.error}[level]
    msg(f"Fiabilité : **{level}**" + ("" if not e["details"]["raisons"] else " — " + " ; ".join(e["details"]["raisons"])))

    left, right = st.columns([1, 1])
    with left:
        st.subheader("Pourquoi ce montant ?")
        ex = e["details"]["explication"]
        st.caption(f"Point de départ : loyer moyen du modèle ≈ {ex['loyer_de_reference']:,.0f} $. "
                   "Chaque facteur augmente (+) ou diminue (−) l'estimation.")
        fac = pd.DataFrame(ex["facteurs"]).set_index("facteur")
        st.bar_chart(fac["effet_pct"], horizontal=True, color="#1f6feb")
    with right:
        st.subheader("Biens comparables")
        comps = pd.DataFrame(e["details"]["comparables"])
        m = folium.Map(location=[e["inputs"]["latitude"], e["inputs"]["longitude"]], zoom_start=12)
        folium.Marker([e["inputs"]["latitude"], e["inputs"]["longitude"]], tooltip="Votre logement",
                      icon=folium.Icon(color=COLORS[level], icon="home")).add_to(m)
        for _, c in comps.iterrows():
            folium.CircleMarker([c["latitude"], c["longitude"]], radius=7, fill=True, color="#1f6feb",
                                tooltip=f"{c['price']:,.0f} $ — {c['square_feet']:.0f} pi², {c['bedrooms']:.0f} ch.").add_to(m)
        st_folium(m, height=300, use_container_width=True, returned_objects=[])
    st.dataframe(comps[["cityname", "price", "square_feet", "bedrooms", "bathrooms", "price_per_sqft", "distance_km"]]
                 .rename(columns={"cityname": "Ville", "price": "Loyer $", "square_feet": "Surface pi²", "bedrooms": "Ch.",
                                  "bathrooms": "SdB", "price_per_sqft": "$/pi²", "distance_km": "Distance km"}),
                 hide_index=True, use_container_width=True)
    with st.form(f"fb_{e['id']}"):
        st.caption("Vous connaissez le loyer réel ? Il sert à mesurer la qualité du modèle en production.")
        real = st.number_input("Loyer réel ($/mois)", min_value=51.0, max_value=50000.0, value=float(e["loyer_estime"]))
        if st.form_submit_button("Envoyer le loyer réel") and call("post", f"/api/v1/estimations/{e['id']}/feedback",
                                                                   json={"loyer_reel": real}):
            st.success("Merci, retour enregistré.")


def estimate_page():
    st.header("Estimer un loyer")
    with st.form("estimate"):
        c1, c2, c3 = st.columns(3)
        city = c1.selectbox("Ville (démo)", list(CITIES) + ["Autre (coordonnées)"])
        lat0, lon0 = CITIES.get(city, (40.7128, -74.006))
        lat = c2.number_input("Latitude", value=lat0, format="%.4f")
        lon = c3.number_input("Longitude", value=lon0, format="%.4f")
        c1, c2 = st.columns(2)
        cityname = c1.text_input("Nom de la ville", value=city.split(",")[0] if "," in city else "New York")
        state = c2.text_input("État (code à 2 lettres)", value=city.split(", ")[1] if "," in city else "NY", max_chars=2)
        c1, c2, c3 = st.columns(3)
        sqft = c1.number_input("Surface (pi²)", 100, 10000, 850, step=25)
        beds = c2.number_input("Chambres", 0, 10, 2)
        baths = c3.number_input("Salles de bain", 0.5, 10.0, 1.0, step=0.5)
        amen = st.multiselect("Équipements", AMENITIES, default=["Parking", "Dishwasher"])
        c1, c2, c3 = st.columns(3)
        pets = c1.multiselect("Animaux acceptés", ["Cats", "Dogs"])
        photo = c2.selectbox("Photo dans l'annonce", ["Yes", "Thumbnail", "No"])
        fee = c3.checkbox("Frais d'agence")
        go = st.form_submit_button("Estimer", type="primary")
    if go:
        body = {"square_feet": sqft, "bedrooms": int(beds), "bathrooms": baths, "latitude": lat, "longitude": lon,
                "cityname": cityname, "state": state.upper(), "amenities": amen, "pets_allowed": pets,
                "has_photo": photo, "fee": fee}
        res = call("post", "/api/v1/estimations", json=body)
        if res:
            st.session_state.last = res
    if st.session_state.get("last"):
        st.divider()
        result_view(st.session_state.last)


def history_page():
    st.header("Historique de mes estimations")
    rows = call("get", "/api/v1/estimations", params={"limit": 200}) or []
    if not rows:
        st.info("Aucune estimation pour l'instant.")
        return
    df = pd.DataFrame([{"Date": r["created_at"][:16].replace("T", " "), "Zone": r["zone"], "Surface": r["inputs"]["square_feet"],
                        "Estimé $": r["loyer_estime"], "Intervalle": f"{r['intervalle_80'][0]:.0f}–{r['intervalle_80'][1]:.0f}",
                        "Fiabilité": r["fiabilite"], "Réel $": r["loyer_reel"], "Version": r["model_version"], "id": r["id"]} for r in rows])
    st.dataframe(df.drop(columns="id"), hide_index=True, use_container_width=True)
    pick = st.selectbox("Revoir une estimation", df["id"], format_func=lambda i: f"{df.set_index('id').loc[i, 'Date']} — {df.set_index('id').loc[i, 'Zone']}")
    if pick:
        result_view(next(r for r in rows if r["id"] == pick))


def analyst_page():
    st.header("Vue analyste")
    model = call("get", "/api/v1/model")
    if model:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Version du modèle", model["version"])
        c2.metric("MAE test", f"{model['mae_test']:.0f} $" if model["mae_test"] else "—")
        c3.metric("MAE référence", f"{model['mae_reference']:.0f} $" if model["mae_reference"] else "—")
        c4.metric("Couverture 80 %", f"{model['couverture_intervalle_80']:.1%}" if model["couverture_intervalle_80"] else "—")
    fb = call("get", "/api/v1/analytics/feedback")
    if fb:
        st.subheader("Qualité en production (loyers réels reçus)")
        st.dataframe(pd.DataFrame(fb["par_version"]), hide_index=True, use_container_width=True)
    zones = call("get", "/api/v1/analytics/zones")
    if zones:
        st.subheader("Erreur hors ligne par État (jeu de test)")
        off = pd.DataFrame(zones["hors_ligne_par_etat"])
        if len(off):
            st.dataframe(off.rename(columns={"zone": "État"}), hide_index=True, use_container_width=True)
        st.subheader("Activité par zone")
        st.dataframe(pd.DataFrame(zones["en_ligne_par_zone"]), hide_index=True, use_container_width=True)


if not st.session_state.get("token"):
    login_page()
else:
    with st.sidebar:
        st.markdown(f"**{st.session_state.email}**  \nrôle : `{st.session_state.role}`")
        pages = ["Estimer", "Historique"] + (["Vue analyste"] if st.session_state.role in ("analyste", "admin") else [])
        page = st.radio("Navigation", pages)
        if st.button("Se déconnecter"):
            st.session_state.clear()
            st.rerun()
        if st.button("Supprimer mon compte", type="secondary") and call("delete", "/api/v1/me") is not None:
            st.session_state.clear()
            st.rerun()
        st.caption("Données : UCI *Apartment for Rent Classified* (CC BY 4.0). Estimations indicatives, marché américain 2019.")
    {"Estimer": estimate_page, "Historique": history_page, "Vue analyste": analyst_page}[page]()
