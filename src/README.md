# Warehouse

Une interface web et une API de catalogue produits.

Pré-requis :

- Un système Linux ;
- Python 3.10 minimum ;
- Connaissances de base du langage Python.


## Premier démarrage: données en RAM uniquement

Ce projet ne stocke les données que en RAM : elles sont perdues au
redémarrage. Ce sera à vous de le compléter pour que les données soient
stockées dans MongoDB.

Pour le démarrer :

```bash
# 1. Virtualenv + dépendances
sudo apt install python3-virtualenv
virtualenv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

# 2. Démarrer MongoDB 8 (nécessaire pour le backend Mongo, le seeding
# et les tests)
docker compose up -d

# 3. Lancer l'API (backend de référence en mémoire uniquement :
# catalogue neuf et vide à chaque démarrage) :
STORE_BACKEND=memory python run.py
```

L'API tourne sur `http://localhost:5000`. À essayer :

```bash
curl http://localhost:5000/meta
curl "http://localhost:5000/api/products?page=1&sort_field=price&sort_ascending=true"
curl "http://localhost:5000/api/products/stats"
```


## Les backends

Deux backends implémentent le même contrat de repository :

- `memory_repository.py:InMemoryProductRepository` :
  l'implémentation de référence. Toute donnée stockée ici est perdue au
  redémarrage du service.
- `mongo_repository.py:MongoProductRepository` :
  implémentation persistante MongoDB. Les produits référencent les documents
  `category` et `brand`; les lectures les matérialisent avec `$lookup`, ce qui
  rend les renommages visibles sans réécrire le catalogue.

La variable d'environnement `STORE_BACKEND` est facultative et vaut `memory`
par défaut. Pour basculer sur l'implémentation MongoDB, donnez-lui la
valeur `mongo`. Par exemple:

```bash
STORE_BACKEND=mongo python run.py
```

ou

```bash
export STORE_BACKEND=mongo
python run.py
```


## Génération de données

Le script `seed.py` génère des produits et les insère dans la base de données
MongoDB.

Pour pouvoir l'utiliser, vous devez d'abord compléter `MongoProductRepository`.

```bash
python seed.py --reset         # d'abord effacer toute la base de données, puis insérer
python seed.py --count 100000  # une autre taille (minimum : 20000)
```

Le jeu de données est déterministe (graine RNG fixe), sauf `created_at`. Toutes
les insertions passent par `create_products` par lots de 500 ; `seed.py` ne
construit volontairement aucun index. C'est l'application qui le fait au
démarrage.

Au démarrage, `ensure_indexes()` crée les index uniques des entités et les
index composites des produits (`category_id`/`brand_id` avec prix, date et
identifiant, ainsi que les parcours rating/stock et date/id). Ils sont
idempotents. Pour analyser une requête depuis Python, le repository Mongo
expose `explain_list_products(ProductQuery(...))`, qui retourne le plan
MongoDB de l'agrégation utilisée pour la liste.


## Tests

```bash
pytest
```

Ces tests automatiques testent le backend `memory` aussi bien que le backend
`mongo`. Tant que vous n'aurez pas implémenté correctement le backend `mongo`,
ils échoueront.

Pour ne lancer qu'un seul test, utiliser son identifiant complet tel que
donné par `pytest -v` (les guillemets sont obligatoires : sans eux, le
shell interprète les crochets) :

```bash
pytest "tests/test_repository.py::test_get_product_missing[memory]"
```

Avec `--log-level INFO`, les lignes journalisées apparaissent dans le rapport
des tests qui échouent ; avec `--log-cli-level INFO` en plus, elles
s'affichent aussi en direct pendant l'exécution :

```bash
pytest --log-level INFO --log-cli-level INFO
```


## Mesure des performances

Le script `bench.py` (bibliothèque standard uniquement) mesure les temps de
réponse de l'API : moyenne / min / max en millisecondes sur N allers-retours
par scénario. L'API doit être en cours d'exécution, et idéalement alimentée
par `seed.py` : sur un catalogue vide, les scénarios de liste et de
consultation d'un produit sont ignorés.

```bash
python bench.py --url http://localhost:5000 --runs 5
```


## Avertissement

Ceci est un exercice pédagogique, pas un produit. Aucune mesure de
sécurité n'est implémentée : pas d'authentification ni
d'autorisation, et la validation des entrées n'est pas une priorité.
N'exposez jamais cette application à un réseau que vous ne
contrôlez pas.
