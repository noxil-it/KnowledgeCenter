#!/bin/sh
# Startet Text Embeddings Inference mit begrenzter Eingabelänge.
#
# TEI wärmt beim Start mit der maximalen Eingabelänge des Modells auf. Bei bge-m3
# und bge-reranker-v2-m3 sind das 8192 Token; der Aufwärmlauf braucht dann über
# 8 GB RAM und der Container wird beendet. Die Länge steht in
# sentence_bert_config.json. Das Modellverzeichnis ist nur lesend eingebunden und
# bleibt unverändert (Prüfsummen), deshalb wird hier ein Arbeitsverzeichnis mit
# Verweisen auf die Modelldateien und einer eigenen sentence_bert_config.json gebaut.
set -eu

if [ ! -f "$MODEL_DIR/onnx/model.onnx" ]; then
    echo "Modell fehlt: $MODEL_DIR (scripts/fetch_models.py ausführen, siehe docs/KI.md)" >&2
    exit 1
fi

work=/tmp/model
rm -rf "$work"
mkdir -p "$work"
ln -s "$MODEL_DIR"/* "$work"/
rm -f "$work/sentence_bert_config.json"
printf '{"max_seq_length": %s, "do_lower_case": false}\n' "$MAX_INPUT_TOKENS" > "$work/sentence_bert_config.json"

exec text-embeddings-router --model-id "$work" --port 80 --auto-truncate --max-batch-tokens "$MAX_BATCH_TOKENS"
