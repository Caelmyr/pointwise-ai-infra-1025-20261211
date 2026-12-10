# SpanTap

## Local Python 3.11

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m spantap demo
PYTHONPATH=src python3 -m spantap bench --count 1000
PYTHONPATH=src python3 -m spantap fuzz --runs 9
```

## Inference incident workflow

SpanTap indexes inference traces and issues tap work orders. Run from the project directory.

```sh
export PYTHONPATH=src
python3 -m spantap ingest cold examples/normal.jsonseq --chunk 1
python3 -m spantap report cold
python3 -m spantap dispatch cold delayed origin 1 100 120 elapsed
python3 -m spantap check-return delayed origin 1 108 12
python3 -m spantap submit delayed origin 1 108 12
python3 -m spantap diagnosis delayed
python3 -m spantap serve
```

Use `--state DIRECTORY` before the subcommand for a separate incident store. `GET /routes` shows paths. Each incident has one tap reservation.

## Optional Docker Compose

Launch the API with `docker compose up --build`.
