# Pilote Maroc : protocole de collecte

Le modèle livré est entraîné sur des annonces américaines (UCI, CC BY 4.0). Il ne s'applique pas au Maroc : autre marché, autre devise, autres équipements. Il faut donc un jeu marocain.

**État actuel** : la chaîne est prête et testée, mais aucune annonce marocaine n'a encore été collectée. Les tests de [`tests/test_maroc.py`](../../tests/test_maroc.py) tournent sur un jeu **synthétique**, qui ne sert qu'à vérifier le code. Aucun chiffre tiré de ce jeu n'est un résultat sur le marché marocain.

## Pourquoi pas un jeu existant

Nous n'avons pas trouvé de jeu ouvert d'annonces de **location** au Maroc avec une licence claire.

- Les indices publics (Mouldar, Global Property Guide) donnent des moyennes par ville. On ne peut pas entraîner un modèle sur des moyennes.
- Les extracteurs commerciaux (Mubawab, Avito) collectent automatiquement des données de sites dont les conditions d'utilisation l'encadrent.
- Ces annonces contiennent aussi des noms et des numéros de téléphone (loi 09-08).

## Collecte retenue

1. **Volume** : 300 annonces au minimum (la chaîne refuse en dessous), 1 000 visées, sur 4 villes : Casablanca, Rabat, Marrakech, Tanger.
2. **Source** :
   - relevé manuel d'annonces consultées une à une (`releve_manuel`) ;
   - ou données transmises par une agence partenaire avec son accord écrit (`agence`, `partenaire`).
   - Pas d'extraction automatique d'un site sans autorisation.
3. **Champs** : uniquement ceux de [`modele_collecte.csv`](modele_collecte.csv).
   - Jamais de nom, de téléphone, d'adresse exacte, de photo ou de lien vers l'annonceur.
   - Les coordonnées sont celles du **centre du quartier**, pas du logement.
4. **Une ligne par logement** : les doublons (même ville, quartier, surface, loyer et date) sont rejetés.

| Champ | Type | Exemple |
|---|---|---|
| `loyer_mad` | loyer mensuel, charges comprises si indiqué | 7500 |
| `surface_m2` | surface habitable | 95 |
| `chambres`, `salles_de_bain` | entiers | 2, 1 |
| `ville` | une des villes du contrat | Rabat |
| `quartier` | nom usuel | Agdal |
| `latitude`, `longitude` | centre du quartier | 33.996, -6.850 |
| `meuble` | true / false | false |
| `etage` | vide si inconnu | 3 |
| `equipements` | liste séparée par des virgules | parking,ascenseur,climatisation |
| `date_annonce` | AAAA-MM-JJ | 2026-11-20 |
| `source` | releve_manuel, partenaire ou agence | releve_manuel |

Équipements reconnus : parking, ascenseur, piscine, climatisation, terrasse, balcon, concierge, cuisine_equipee, chauffage, jardin, securite.

## Entraîner et évaluer

Placer le fichier dans `data/maroc/annonces.csv`. Ce dossier est hors Git, comme les données UCI. Puis lancer :

```powershell
python -m loyer.maroc --csv data/maroc/annonces.csv
```

La commande applique le même contrat, la même méthode et les mêmes objectifs que le modèle américain :

- contrat Pandera strict, qui refuse toute colonne en trop (donc toute donnée personnelle) ;
- découpage **temporel** 60/20/20 : on prédit des annonces plus récentes que celles apprises ;
- gradient boosting sur le log du loyer, fourchette conforme à 80 % ;
- comparaison à une référence : prix au m² médian du quartier, sinon de la ville.

Le rapport est écrit dans `reports/maroc_evaluation.json`. Les objectifs sont le ratio MAE ≤ 0,80 et une couverture entre 75 et 85 %.

## Limites attendues

Avec quelques centaines d'annonces, l'erreur sera plus forte qu'aux États-Unis, et les quartiers rares seront mal couverts. Ce sont précisément les cas où la fourchette et le signal de doute sont utiles.

Une annonce affiche un prix demandé, pas le loyer signé. Les loyers réels saisis après le bail, déjà prévus dans l'application, restent la seule mesure de la vraie qualité.
