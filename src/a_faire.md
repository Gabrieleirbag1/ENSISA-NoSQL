# TODO

## Séance 1
### Implementation python doit utiliser 3 collections:
- product
- category
- brand

## Séance 2
### Benchmark avec index et sans index
git pull du git originel ! et prend en compte les nouvelles modifs en 1er !
le lookup est-il fait ?
en utilisant seed.py et benchmark
fais des explain(), se familiariser avec sa sortie ! attention question dans le prochain QCM !!!

## Séance 3 (TD3, `td/td3.pdf`)
### Schéma dénormalisé (embedding)
- `product` embarque `category: str` et `brand: str` ; plus de collections `category` / `brand`
- comparer avec le schéma normalisé (bench.py) : plus rapide en lecture, mises à jour (renommage) bien plus coûteuses
- attention à la taille max d'un document (16 Mo)

## Séance 4 (TD4, `td/td4.pdf`)
### Projections et pipelines d'agrégation (slides, pas d'exercice imposé)
git pull du git originel : nouveau `cluster/docker-compose.yml` (cluster shardé 3 shards, alternative au mongod seul)
- projections `find` : inclusion `{ name: 1 }`, exclusion `{ password: 0 }`, notation pointée `"customer.city"`
- `aggregate` : `$sort` + `$group` / `$first`, décompte `$count: {}`, `$project` (inclusion / exclusion), `$lookup`
- ordre optimal : `$match` → `$project` → `$group` → `$sort` → `$limit` (convention, non vérifiée par MongoDB)
- autres bases NoSQL : InfluxDB, Memcache, Libdb
