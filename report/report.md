---
lang: fr
---

```{=typst}
#set page(paper: "a4", margin: (x: 2cm, y: 2cm), numbering: none)
#set text(font: ("Segoe UI", "Arial"), size: 10.5pt, lang: "fr")
#set par(justify: true, leading: 0.65em)
#show raw: set text(size: 8.5pt)
#align(center)[
  #v(1.2cm)
  #text(size: 13pt, weight: "bold", fill: rgb("#1e3a8a"))[
    INSTITUT SUPÉRIEUR DE GESTION DE TUNIS
  ]
  #v(0.2cm)
  #text(size: 11pt, fill: rgb("#475569"))[
    3ème Année Licence Nationale en Business Intelligence — Classe 3 BI2
  ]
  #v(1.8cm)
  #line(length: 80%, stroke: 1.5pt + rgb("#1e3a8a"))
  #v(0.7cm)
  #text(size: 21pt, weight: "bold", fill: rgb("#0f172a"))[
    Conception, Alimentation ETL et Exploitation OLAP d'un Entrepôt de Données Logistiques
  ]
  #v(0.5cm)
  #text(size: 13pt, fill: rgb("#334155"))[
    Modélisation en Étoile sous PostgreSQL, Pipeline `pygrametl`, Cube OLAP `Atoti` et Automatisation Streamlit
  ]
  #v(0.7cm)
  #line(length: 80%, stroke: 1.5pt + rgb("#1e3a8a"))
  #v(1.5cm)
  #rect(width: 85%, fill: rgb("#f8fafc"), stroke: 1pt + rgb("#cbd5e1"), radius: 6pt, inset: 14pt)[
    #align(left)[
      *Module :* Langages de programmation évolués – BI (LE&BI) \
      *Source de données :* P3 (`Projet3.csv`) — Fournisseurs et livraisons logistiques \
      *Réalisé par (Binôme) :* Nedhir Souissi & Dhia Khemiri \
      *Classe :* 3 BI2 (3ème LNBI) \
      *Enseignants :* Zahra Kodia & Kamel Khemissi \
      *Date de remise :* Décembre 2026
    ]
  ]
  #v(2.5cm)
  #text(size: 9.5pt, fill: rgb("#64748b"))[
    Année universitaire 2026–2027 — Livrable académique (usage non commercial)
  ]
]
#pagebreak()
#set page(numbering: "1")
#outline(title: [Table des matières], depth: 2, indent: 1.5em)
#pagebreak()
```

# Introduction et contexte du projet

Ce projet s'inscrit dans le cadre du module **LE&BI** (3ème LNBI, classe **3 BI2**, ISG Tunis). L'objectif consiste à concevoir et automatiser une chaîne décisionnelle complète à partir du fichier source **`P3` (`Projet3.csv`)**, regroupant des enregistrements de livraisons logistiques effectuées par des fournisseurs entre des pays d'origine et des pays de destination sur la période 1970–2007.

Plutôt que de relier directement une interface de visualisation au fichier CSV brut, le système met en œuvre une architecture décisionnelle structurée en couches séparées :

1. **Stockage décisionnel (Data Warehouse)** sous **PostgreSQL 14** (`bi_projet3_dw`, schéma `dw`) modélisé en étoile, accompagné de vues analytiques métier.
2. **Chaîne ETL reproductible** écrite en Python 3.12 avec **`pygrametl 2.9`**, incluant la validation stricte des formats, le journal des lignes rejetées et l'idempotence transactionnelle.
3. **Tableau de bord interactif** basé sur **Plotly**, respectant rigoureusement la continuité temporelle réelle des données (sans interpolation des années manquantes).
4. **Moteur OLAP multidimensionnel** sous **`Atoti 6.2.4`**, offrant les opérations classiques (*Roll-up*, *Drill-down*, *Slice*, *Dice* et *Pivot*) validées face aux requêtes SQL du Data Warehouse.
5. **Interface d'automatisation Streamlit** permettant de configurer la base, choisir les sources, exécuter l'ETL, consulter les analyses et lancer toute la chaîne en un seul clic.
6. **Volet prédictif Machine Learning (Bonus)** évaluant de manière strictement chronologique la prévision annuelle des quantités et des montants de commande.

---

# Analyse du jeu de données `P3` (`Projet3.csv`) et dictionnaire de métadonnées

Une phase de profilage systématique sur le fichier brut `Projet3.csv` (467 352 octets, encodage UTF-8, séparateur `;`, fins de ligne CRLF) a précédé toute modélisation afin d'éviter les hypothèses implicites.

## Profilage quantitatif et anomalies observées

Le fichier compte **5 003 lignes physiques** : 1 ligne d'en-tête suivie de **5 002 lignes de données** (numérotées de `2` à `5003`). L'analyse colonne par colonne révèle les faits suivants :

- **Format de ligne :** toutes les lignes de données contiennent exactement 9 champs séparés par `;` (`0` ligne structurellement malformée). En revanche, la ligne **`3601`** est entièrement vide (`;;;;;;;;`).
- **Identifiant source `id` :** bien qu'exprimé parfois sous forme décimale dans des exports similaires, chaque valeur non nulle de `id` est mathématiquement entière entre `1` et `5000`. Toutefois, **`id = 6`** apparaît deux fois aux lignes `7` et `8`, avec des valeurs strictement identiques sur les 9 colonnes.
- **Plage temporelle (`DateLivraison`) :** les 5 001 lignes non vides possèdent une date valide au format `DD/MM/YYYY HH:MM`, allant du `01/01/1970 07:35` au `22/12/2007 05:07`. Seules **30 années** sont représentées ; **8 années** sont totalement absentes du fichier (`1973, 1976, 1979, 1981, 1984, 1988, 1991, 1995`).
- **Durée de livraison (`TempsLivraison`) :** 5 000 lignes respectent le format `MM:SS.s` (de `00:00.0` soit `0,0 s` à `54:56.0` soit `3 296,0 s`, toutes inférieures à 1 440 minutes). La ligne **`998`** (`id = 996`) contient en revanche une chaîne horodatée invalide : `2006-02-29 06:41:36.000` (qui correspond de surcroît à une année non bissextile).
- **Quantité (`Qte`) et Prix (`PrixCommande`) :** aucune valeur négative ni nulle. `Qte` présente 39 valeurs décimales non entières (jusqu'à 2 décimales, min `0,22`, max `99 977`). `PrixCommande` va jusqu'à 4 décimales (min `0,2297`, max `99 967,1189`). La corrélation linéaire entre `Qte` et `PrixCommande` est quasi nulle (`r = -0,0006`), ce qui confirme que `PrixCommande` correspond au montant total de la ligne de commande et non à un prix unitaire multiplié par `Qte`.
- **Fournisseurs (`NomFournisseur`, `AddressFournisseur`) :** 165 fournisseurs distincts et 191 adresses distinctes (incluant des libellés bruts conservés tels quels comme `talend@apres91` sur `id=1` ou `unknown` sur `id=4`). Chaque fournisseur apparaît avec **17 à 41 adresses différentes** et **13 à 33 pays d'origine différents**, y compris au cours d'une même journée (15 paires `(Fournisseur, Jour)` ont plusieurs `idPays`).
- **Identifiants pays (`idPays`, `idPaysLivraison`) :** 53 codes origine (`0`, `1..50`, `98`, `99`) et 51 codes destination (`1..50`, `99`), soit 53 codes uniques au total. Aucune table de correspondance vers des noms de pays n'existe dans la source.

## Dictionnaire des métadonnées sources

| Colonne source | Type source observé | Type cible DW | Plage / Cardinalité observée | Règle de qualité et remarques |
| --- | --- | --- | --- | --- |
| `id` | Entier texte | `INTEGER` (`source_id`) | `1` à `5 000` (4 999 uniques) | Doit être entier et non nul ; rejet du doublon strict ligne `8` (`id=6`). |
| `NomFournisseur` | Chaîne | `VARCHAR(100)` | 165 valeurs distinctes | Chaîne non vide, trimmée sans altérer la casse d'origine. |
| `AddressFournisseur` | Chaîne | `VARCHAR(100)` | 191 valeurs distinctes | Conservée par ligne sur la table de faits (car variable par livraison). |
| `idPays` | Entier | `INTEGER` | 53 codes (`0`, `1..50`, `98`, `99`) | Conservé sous la forme `Pays <id>`. Codes spéciaux `0, 98, 99` signalés. |
| `idPaysLivraison` | Entier | `INTEGER` | 51 codes (`1..50`, `99`) | Rattaché à la dimension rôle `dim_pays` via `pays_livraison_sk`. |
| `DateLivraison` | `DD/MM/YYYY HH:MM` | `DATE` + `TIME` | `1970-01-01` à `2007-12-22` | Date ventilée vers `dim_temps` ; composante horaire conservée sur le fait. |
| `TempsLivraison` | `MM:SS.s` | `NUMERIC(10,1)` (s) | `0,0` s à `3 296,0` s | Rejet si format invalide (`ligne 998`) ou secondes $\ge 60$ ; drapeau d'anomalie si $> 1\,440$ min. |
| `Qte` | Décimal (2 déc.) | `NUMERIC(12,2)` | `0,22` à `99 977,00` | Strictement $> 0$ ; unité de mesure non spécifiée dans la source. |
| `PrixCommande` | Décimal (4 déc.) | `NUMERIC(14,4)` | `0,2297` à `99 967,1189` | Strictement $> 0$ ; additif ; devise non spécifiée dans la source. |

---

# Modélisation de l'entrepôt de données (`bi_projet3_dw`)

L'entrepôt de données est hébergé dans une base PostgreSQL dédiée (`bi_projet3_dw`) et isolé dans le schéma `dw` défini dans `sql/create_dw.sql`.

## Choix du grain et architecture en étoile

Le **grain** retenu pour la table de faits `dw.fact_livraison` est **une ligne de livraison acceptée issue de `Projet3.csv`**. Chaque ligne représente un envoi logistique unitaire identifié par `source_id`, caractérisé par une date/heure, un fournisseur, un pays d'origine, un pays de destination, une durée de livraison, une quantité et un prix de commande.

![Schéma en étoile de l'entrepôt dw (bi_projet3_dw)](assets/star_schema.svg){width=94%}

## Dictionnaire des tables et vues créées

- **`dw.dim_fournisseur` (165 lignes) :** clé de substitution `fournisseur_sk`, clé métier unique `nom_fournisseur` et attribut descriptif `derniere_adresse_observee`. Conformément aux résultats du profilage, cet attribut reflète uniquement la **dernière adresse observée chronologiquement** pour faciliter l'affichage synthétique ; l'adresse exacte utilisée lors de chaque livraison est préservée sur `dw.fact_livraison.adresse_fournisseur_source`.
- **`dw.dim_pays` (53 lignes) :** dimension à rôle partagé (*role-playing dimension*) regroupant l'union des identifiants `idPays` et `idPaysLivraison`, avec `code_pays_source`, `libelle_pays` (`Pays <id>`) et le booléen `est_code_special` (`TRUE` pour les codes `0`, `98`, `99` hors plage `1..50`). Deux vues PostgreSQL (`dw.v_pays_origine` et `dw.v_pays_livraison`) matérialisent explicitement les deux rôles dans les requêtes et outils BI.
- **`dw.dim_temps` (3 847 lignes) :** clé entière déterministe `temps_sk` au format `YYYYMMDD`, `date_complete`, `annee`, `trimestre`, `trimestre_libelle`, `mois`, `mois_libelle`, `jour`, `jour_libelle` et `jour_semaine` (libellés français).
- **`dw.fact_livraison` (4 999 lignes) :** regroupe les clés étrangères vers les 3 dimensions, les attributs dégénérés (`heure_livraison`, `heure_jour`, `adresse_fournisseur_source`, `temps_livraison_brut`) et les mesures exactes (`temps_livraison_sec`, `flag_duree_anomalie`, `qte`, `prix_commande`). Des index B-Tree couvrent les 4 clés étrangères ainsi que `source_id`.
- **`dw.etl_run_log` :** table d'audit enregistrant chaque exécution ETL (`started_at`, `finished_at`, `duration_sec`, compteurs de réconciliation, `status` et `error_message` éventuel).
- **`dw.v_livraisons_analyse` :** vue analytique complète joignant `fact_livraison`, `dim_temps`, `dim_fournisseur`, `v_pays_origine` et `v_pays_livraison`. C'est l'unique point d'entrée utilisé par le tableau de bord, le cube Atoti et le module ML.

## Pourquoi `dim_temps` contient 3 847 dates contre 3 848 dans le CSV brut ?

Lors du profilage initial du fichier brut `Projet3.csv`, on recense **3 848 dates calendaires distinctes** parmi les 5 001 lignes datées. Après exécution de l'ETL, `dw.dim_temps` contient exactement **3 847 lignes**. La vérification directe sur la base et le fichier brut explique cet écart d'une unité sans aucune perte silencieuse :

- La date **`1972-12-01`** (`01/12/1972 03:08`) n'apparaît **qu'une seule fois** dans l'ensemble du fichier `Projet3.csv`, précisément à la **ligne `998`** (`id = 996`, fournisseur `Pete's Auto Repair`).
- Cette ligne `998` étant **rejetée** avant le chargement car son champ `TempsLivraison` vaut `'2006-02-29 06:41:36.000'` (format incompatible avec `MM:SS.s`), la dimension `dw.dim_temps` — alimentée dynamiquement par `pygrametl` à partir des livraisons acceptées — ne crée pas de ligne orpheline pour le `1972-12-01`.
- On vérifie ainsi exactement : $3\,848 - 1 = 3\,847$ dates dans `dw.dim_temps`, et `0` ligne sans correspondance dans `fact_livraison`.

---

# Pipeline ETL (`pygrametl`) et réconciliation des données

L'ETL est implémenté dans `etl.py` autour de la bibliothèque **`pygrametl 2.9`** (`CachedDimension` avec `prefill=True` pour les 3 dimensions et `BatchFactTable` avec `batchsize=500` pour les faits), à l'intérieur d'une transaction PostgreSQL unique garantissant le *tout ou rien* (*rollback* complet en cas d'erreur).

## Stratégie d'idempotence et correction technique

Afin que des exécutions répétées depuis l'interface Streamlit ne produisent ni doublons ni échecs sur contrainte unique :

1. La fonction `run_etl()` réalise un `TRUNCATE TABLE dw.fact_livraison RESTART IDENTITY` au début de la transaction avant de réinsérer l'ensemble des faits validés, tout en préservant et réutilisant les clés de substitution existantes dans `dim_pays`, `dim_fournisseur` et `dim_temps` via `CachedDimension.ensure()`.
2. Lors de l'intégration sur Python 3.12 avec `pygrametl 2.9`, nous avons constaté que `Dimension.insert()` invoque `idfinder(row, namemapping)` avec deux paramètres ; les générateurs de clés (`_next_id` et `dim_temps`) ont donc été adaptés pour accepter les deux arguments.
3. En fin de transaction, `fact_table.endload()` vide le dernier tampon d'insertion, les dernières adresses observées sont synchronisées sur `dim_fournisseur`, puis une requête SQL vérifie `0` clé étrangère orpheline et la concordance exacte du nombre de lignes chargées.

## Équations de réconciliation et journal des rejets

Chaque exécution sur `Projet3.csv` satisfait les deux identités comptables suivantes :

$$\text{Lignes brutes } (5\,002) = \text{Lignes analysées } (5\,002) + \text{Lignes malformées } (0)$$

$$\text{Lignes analysées } (5\,002) = \text{Lignes acceptées } (4\,999) + \text{Lignes rejetées } (3)$$

Les **3 lignes rejetées** sont consignées avec leur numéro de ligne d'origine dans `rejected/rejected_records_latest.csv` ainsi que dans l'interface Streamlit :

```{=typst}
#table(
  columns: (9%, 10%, 34%, 47%),
  align: (center, center, left, left),
  inset: 6pt,
  stroke: 0.5pt + rgb("#cbd5e1"),
  [*Ligne*], [*id source*], [*Motif exact du rejet*], [*Extrait de l'enregistrement brut*],
  [*8*], [`6`], [#text(size: 8pt, font: "Consolas")[EXACT_DUPLICATE_ROW]], [#text(size: 7.5pt, font: "Consolas")[6;Kermit the Pet Shop;\ 1860 Parkside Ln.;28;15;\ 17/08/2003 10:07;00:00.0;16087;29924.9294]],
  [*998*], [`996`], [#text(size: 8pt, font: "Consolas")[INVALID_DELIVERY_DURATION_FORMAT:\ 2006-02-29 06:41:36.000]], [#text(size: 7.5pt, font: "Consolas")[996;Pete's Auto Repair;\ 654 Walnut Rd.;20;30;\ 01/12/1972 03:08;2006-02-29 06:41:36.000;27126;24953.9059]],
  [*3601*], [_(aucun)_], [#text(size: 8pt, font: "Consolas")[EMPTY_ROW]], [#text(size: 7.5pt, font: "Consolas")[;;;;;;;;]],
)
```

Après chargement de deux exécutions consécutives sur `bi_projet3_dw`, les totaux exacts en base PostgreSQL restent strictement stables :

- **`dw.fact_livraison` :** `4 999` lignes, `0` clé étrangère orpheline.
- **`SUM(qte)` :** `251 965 159,60` (`NUMERIC(12,2)`).
- **`SUM(prix_commande)` :** `249 427 434,6743` (`NUMERIC(14,4)`).

---

# Tableau de bord analytique et résultats métier

Le module `dashboard.py` interroge la vue `dw.v_livraisons_analyse`, convertit les colonnes `Decimal` de PostgreSQL en types numériques exploitables et expose **4 filtres dynamiques** (Années, Fournisseurs, Pays d'origine, Pays de livraison), **5 indicateurs KPI** et **les 3 visualisations Plotly** exigées par le cahier des charges.

## Indicateurs globaux sur les 4 999 livraisons acceptées

| Indicateur | Valeur globale (1970–2007) |
| --- | --- |
| Nombre total de livraisons | **4 999** |
| Quantité totale (`Qte`, unité source) | **251 965 159,60** |
| Prix total des commandes (`PrixCommande`, unité source) | **249 427 434,6743** |
| Durée moyenne de livraison | **1 630,90 secondes** (~27 min 11 s) |
| Fournisseurs actifs | **165** |
| Volume annuel par année représentée (30 années) | Min **43** — Moyenne **166,63** — Max **481** |

## Principaux classements observés

| Rang | Top 5 Fournisseurs (`PrixCommande`) | Livraisons | `PrixCommande` total | Durée moy. (s) |
| --- | --- | ---: | ---: | ---: |
| 1 | `Salt & Pepper Catering Service` | 41 | 2 393 693 | 1 725,7 |
| 2 | `Got It All Electronics Supply` | 40 | 2 187 176 | 1 808,4 |
| 3 | `Mergenthaler Inc.` | 38 | 2 156 672 | 1 656,4 |
| 4 | `Doll House Rock` | 40 | 2 103 790 | 1 608,4 |
| 5 | `Mail Boxes Et. Al.` | 38 | 2 088 431 | 1 617,3 |

Côté flux géographiques (identifiants conservés), les 5 principaux pays d'origine par `PrixCommande` sont `Pays 48` (`6 074 118`), `Pays 46` (`5 997 524`), `Pays 6` (`5 924 313`), `Pays 14` (`5 883 608`) et `Pays 7` (`5 705 754`). En destination, les 5 premiers sont `Pays 7` (`6 139 072`), `Pays 48` (`5 850 988`), `Pays 36` (`5 786 556`), `Pays 37` (`5 773 756`) et `Pays 6` (`5 725 738`).

Pour la **courbe d'évolution annuelle**, une jointure avec la série complète `1970..2007` place explicitement `None` sur les 8 années manquantes avec l'option Plotly `connectgaps=False` : le graphique montre ainsi des ruptures visibles au lieu d'inventer des livraisons nulles.

---

# Analyse multidimensionnelle OLAP avec `Atoti`

## Choix de `Atoti 6.2.4` et modélisation du cube

Le cahier des charges mentionne `cube` ou `atoti`. Or le paquet Python historique `cubes` (dernier release 2016) est incompatible avec Python 3.12 (suppression de `distutils`/`imp`). Nous avons donc retenu **`atoti 6.2.4`** (exécuté avec `jdk4py` intégré dans l'environnement virtuel).

Le cube **`Livraisons`** (`olap.py`) est construit en `mode="manual"` afin d'éviter les conflits d'ambiguïté de niveaux propres au mode automatique :

- **4 hiérarchies explicites :**
  - `Temps` : `annee` → `trimestre_libelle` → `mois`
  - `Pays_Origine` : `pays_origine_libelle`
  - `Pays_Livraison` : `pays_livraison_libelle`
  - `Fournisseur` : `nom_fournisseur`
- **4 mesures agrégées :** `Nb_Livraisons` (`count_distinct`), `Qte_Totale` (`sum`), `Prix_Total` (`sum`) et `Duree_Moyenne_Sec` (`mean`).

## Opérations OLAP et validation croisée SQL

L'ensemble des 5 opérations exposées par `OlapCubeManager` a été confronté automatiquement aux requêtes SQL `GROUP BY` de PostgreSQL dans `tests/test_olap.py` :

1. **Roll-up :** agrégation aux niveaux `Temps_Annee` (30 années), `Temps_Trimestre`, `Pays_Origine` (53 pays), `Pays_Livraison` (51 pays) ou `Fournisseur` (165 fournisseurs).
2. **Drill-down :** descente hiérarchique `Année → Trimestre → Mois` ou `Pays → Fournisseur`, avec filtre parent optionnel.
3. **Slice :** coupe sur une modalité unique (ex. `Pays_Origine = 'Pays 99'`) ventilée par fournisseur ou année.
4. **Dice :** combinaison multi-filtres via `Level.isin(*args)` (ex. années `2006–2007` $\times$ `Pays 1, Pays 99`).
5. **Tableau croisé (Pivot) :** restitution matricielle `index × colonnes` avec export CSV et Excel.

Toutes les sommes et cardinalités retournées par Atoti coïncident au centième près (`< 1e-2`) avec PostgreSQL.

## Résilience et récupération automatique de session

Dans une application Streamlit mise en cache (`@st.cache_resource`), la session JVM Atoti peut occasionnellement devenir injoignable (fermeture ou coupure locale). Pour empêcher toute interruption lors du changement ou de la suppression de filtres :

- Avant toute requête (`Roll-up`, `Drill-down`, `Slice`, `Dice`, `Pivot`), `OlapCubeManager` exécute un contrôle léger (`is_alive()`).
- Si la session est fermée ou ne répond plus, le gestionnaire ferme proprement l'ancienne session, alloue un port Py4J dynamique libre, recharge la vue `dw.v_livraisons_analyse` depuis PostgreSQL et reconstruit le cube automatiquement avec une tentative de reprise transparente.
- En complément, un bouton **« Initialiser / Actualiser le cube »** dans la section 5 permet de reconstruire le cube sur demande sans erreur ni trace technique.

---

# Application Streamlit et automatisation complète

L'interface `app.py` (en français, découplée de la logique métier) permet de piloter l'intégralité du système depuis un navigateur web, avec mise en cache maîtrisée (`@st.cache_data` et `@st.cache_resource` pour la session JVM Atoti, réinitialisés proprement après chaque ETL). Chaque capture ci-dessous provient directement de l'exécution réelle sur `http://localhost:8501`.

![Section 1 — Configuration PostgreSQL et état en direct du schéma dw](assets/screenshots/01_config_postgresql.png){width=88%}

*Figure 1 : Formulaire de connexion PostgreSQL (mot de passe masqué), initialisation de `bi_projet3_dw`, compteurs temps réel (`165` fournisseurs, `53` pays, `3 847` dates, `4 999` faits) et rappel de la sémantique de `derniere_adresse_observee`.*

![Section 2 — Sélection multi-fichiers CSV et prévisualisation des 10 premières lignes](assets/screenshots/02_sources_donnees.png){width=88%}

*Figure 2 : Sélecteur sécurisé des fichiers CSV de l'espace de travail (et téléversement multi-fichiers), affichant pour `Projet3.csv` les 9 colonnes détectées, les 5 002 lignes brutes et l'aperçu de 10 lignes.*

![Section 3 — Exécution ETL pygrametl, réconciliation et journal des rejets](assets/screenshots/03_etl_pygrametl.png){width=88%}

*Figure 3 : Exécution en direct de l'ETL `pygrametl` avec barre de progression, réconciliation exacte (`5 002 = 4 999 + 3`), `0` clé étrangère orpheline, détail des 3 lignes rejetées (lignes 8, 998, 3601) et historique `dw.etl_run_log`.*

![Section 4 — Tableau de bord analytique : 5 KPIs, 4 filtres dynamiques et 3 graphiques Plotly](assets/screenshots/04_dashboard.png){width=88%}

*Figure 4 : Tableau de bord analytique présentant les 5 KPI, les 4 filtres multicritères, la courbe temporelle préservant les coupures sur les 8 années manquantes, l'histogramme des durées de livraison et le classement Top-N horizontal, avec exports CSV et Excel.*

![Section 5 — Analyse multidimensionnelle OLAP avec le cube Atoti 6.2.4](assets/screenshots/05_olap_atoti.png){width=88%}

*Figure 5 : Interface OLAP Atoti intégrant le bouton « Initialiser / Actualiser le cube » et le basculement entre Roll-up, Drill-down, Slice, Dice et Tableau croisé (ici Roll-up annuel sur 30 lignes avec les 4 mesures et boutons d'export).*

![Section 6 — Automatisation complète en un clic de toute la chaîne BI](assets/screenshots/06_automatisation.png){width=88%}

*Figure 6 : Exécution du bouton « Exécuter tout le processus » enchaînant automatiquement test de connexion, initialisation du schéma, ETL `pygrametl`, rafraîchissement de la vue analytique et construction du cube OLAP Atoti (`5/5` étapes OK).*

---

# Volet prédictif Machine Learning (Bonus)

Le module optionnel `ml.py` évalue s'il est possible d'anticiper les volumes annuels (`PrixCommande` et `Qte`) à partir de variables strictement retardées (`annee`, `lag_1`, `lag_2`, `rolling_mean_3`, `prev_nb_livraisons`, `year_gap`), **sans aucune fuite du futur** et avec un **découpage chronologique strict** (~80 % pour l'entraînement sur `1972–2001`, ~20 % pour le test sur `2002–2007`, sans mélange aléatoire).

![Section 7 — Prévision chronologique annuelle (Naïf, Ridge et Random Forest)](assets/screenshots/07_ml_prevision.png){width=88%}

*Figure 7 : Comparaison visuelle et métrique des trois modèles sur le jeu de test `2002–2007` et projection exploratoire `2008–2010` dans l'onglet bonus.*

## Résultats comparés sur le jeu de test (`2002–2007`)

| Cible annuelle | Modèle | MAE | RMSE | MAPE (%) |
| --- | --- | ---: | ---: | ---: |
| `PrixCommande` | **Random Forest (Arbres régularisés)** | **2 947 780** | **3 883 191** | **31,92 %** |
| `PrixCommande` | Naïf (Persistance $t-1$) | 4 636 481 | 6 342 082 | 66,66 % |
| `PrixCommande` | Ridge (Régression linéaire régularisée) | 10 761 580 | 11 976 430 | 100,12 % |
| `Qte` | **Random Forest (Arbres régularisés)** | **2 942 925** | **3 923 995** | **42,49 %** |
| `Qte` | Naïf (Persistance $t-1$) | 5 065 047 | 6 907 833 | 81,35 % |
| `Qte` | Ridge (Régression linéaire régularisée) | 11 987 390 | 13 349 870 | 111,94 % |

Pour `PrixCommande`, les projections indicatives du modèle Random Forest pour 2008, 2009 et 2010 s'établissent respectivement à `10 384 180`, `12 370 200` et `12 434 400` (en unité source).

## Limites méthodologiques du volet ML

Ces résultats doivent être interprétés avec beaucoup de prudence :
1. **Effectif annuel très réduit :** après calcul des retards `lag_2`, seules 28 années supervisées restent disponibles (~22 années d'entraînement et 6 de test).
2. **Irrégularité de la série et absence de facteur métier :** 8 années manquent entre 1970 et 2007 et le nombre annuel de livraisons fluctue fortement (`43` à `481`) sans variables macroéconomiques ou contractuelles explicatives.
3. **Horizon illustratif uniquement :** les modèles linéaires comme Ridge divergent sur cette variance (`MAPE > 100 %`), tandis que Random Forest lisse vers la moyenne historique. Ce bonus illustre donc surtout la rigueur d'un protocole chronologique face à une baseline naïve.

---

# Transparence, limites et décisions méthodologiques

Une attention particulière a été portée à l'honnêteté analytique : aucune information absente de `Projet3.csv` n'a été inventée ou camouflée.

1. **Identifiants pays numériques sans noms inventés :** `idPays` et `idPaysLivraison` ne contiennent que des entiers (`0..50, 98, 99`). Tous les libellés sont formatés honnêtement en `Pays <id>`, avec le drapeau `est_code_special = TRUE` pour les codes hors plage `1..50` (`Pays 0` : 2 envois origine ; `Pays 98` : 1 envoi origine ; `Pays 99` : 1 envoi origine et 1 envoi destination).
2. **8 années manquantes non interpolées :** les années `1973, 1976, 1979, 1981, 1984, 1988, 1991, 1995` sont absentes du fichier source. Elles ne représentent pas un volume nul prouvé ; la courbe temporelle conserve donc des coupures explicites (`None` + `connectgaps=False`).
3. **Unités de `Qte` et de `PrixCommande` inconnues :** le fichier ne précise ni l'unité physique ni la devise. L'interface, les métadonnées et le rapport mentionnent systématiquement `(unité source)`.
4. **Règle explicite de rejet du doublon exact (`id=6`) :** la ligne `8` est strictement identique sur toutes les colonnes à la ligne `7` (`id=6`) et est donc rejetée en tant que `EXACT_DUPLICATE_ROW`. À l'inverse, les lignes `4641..4650` (similaires par le nom/adresse aux lignes `4631..4640`, mais dotées d'identifiants `id` et de pays de livraison distincts) représentent des commandes légitimes différentes et sont intégralement conservées.
5. **Limitation de `derniere_adresse_observee` et rejet du SCD Type 2 :** une analyse approfondie a montré que chacun des 165 fournisseurs apparaît avec 17 à 41 adresses distinctes et 13 à 33 pays d'origine différents, parfois **au cours de la même journée** (15 paires `(Fournisseur, Jour)` ont plusieurs `idPays`). Il s'agit donc d'une relation N:M liée à chaque expédition et non d'un déménagement historique lent d'un siège social : un SCD Type 2 aurait explosé la dimension fournisseur sans améliorer le suivi. Nous avons donc conservé `adresse_fournisseur_source` directement sur `dw.fact_livraison`, tout en documentant que `dw.dim_fournisseur.derniere_adresse_observee` n'est qu'un repère synthétique.
6. **Licence Atoti Community :** la bibliothèque `atoti 6.2.4` est employée sous licence *Atoti Community Edition EULA*, strictement réservée aux usages académiques et non commerciaux.

---

# Vérification automatisée et conclusion

L'ensemble de la solution a été vérifié de manière automatisée via **`pytest`** (15 tests couvrant validation unitaire CSV, idempotence PostgreSQL et non-fuite de mot de passe, filtres et coupures du tableau de bord, exactitude et récupération automatique des opérations OLAP face au SQL DW, découpage chronologique ML et pipeline complet de bout en bout) ainsi que par contrôle visuel complet des 7 sections Streamlit en navigateur.

| Suite de tests | Périmètre vérifié | Résultat |
| --- | --- | --- |
| `tests/test_validation.py` | Parsing `;`, dates invalides, lignes vides, durées `MM:SS.s`, précision décimale, réconciliation `5002 = 4999 + 3` | **6 / 6 réussis** |
| `tests/test_etl_dw.py` | Masquage mot de passe en échec, double exécution idempotente (`4 999` faits), intégrité FK (`0` orphelin), sommes exactes | **2 / 2 réussis** |
| `tests/test_dashboard.py` | Chargement vue `dw`, 4 filtres, 5 KPI, 3 graphiques Plotly et coupures sur les 8 années absentes | **2 / 2 réussis** |
| `tests/test_olap.py` | Roll-up, Drill-down, Slice, Dice, Pivot `Atoti 6.2.4` vs SQL PostgreSQL et récupération automatique après fermeture de session / retrait des filtres | **2 / 2 réussis** |
| `tests/test_ml.py` | Découpage chronologique `train < test`, métriques Naïf/Ridge/RF, projections 2008–2010 | **1 / 1 réussi** |
| `tests/test_pipeline.py` | Vérification syntaxique `app.py` et exécution E2E complète du pipeline | **2 / 2 réussis** |

En conclusion, la plateforme livrée satisfait l'ensemble des exigences obligatoires du module LE&BI (modélisation en étoile PostgreSQL, ETL `pygrametl` réconcilié et idempotent, tableau de bord Plotly fidèle aux données, cube OLAP `Atoti` validé face au SQL, application Streamlit complète et automatisée en un clic) tout en apportant un volet prédictif ML évalué avec transparence.
