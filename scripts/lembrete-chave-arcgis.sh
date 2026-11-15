#!/usr/bin/env bash
# Lembrete: a chave da ArcGIS (mapas da Esri no app e no painel) vence em VENCE.
# A partir de AVISO_DESDE este script falha (exit 1) e o GitHub manda e-mail toda semana
# até a chave ser trocada. Depois de trocar: gere a chave nova no site da Esri, salve em
# Documents\lesankar-cofre\CONTA-ARCGIS.txt (linha API_KEY=), rode
#   bash C:/lesankar/pacote-endereco-mapa/colocar-chave.sh
# e atualize as duas datas abaixo (nova data de vencimento e 45 dias antes dela).
set -uo pipefail

VENCE=2027-11-14
AVISO_DESDE=2027-10-01

hoje=${HOJE_TESTE:-$(TZ=America/Sao_Paulo date +%F)}   # HOJE_TESTE=2027-10-01 só para testar
dias=$(( ( $(date -d "$VENCE" +%s) - $(date -d "$hoje" +%s) ) / 86400 ))

if [[ "$hoje" < "$AVISO_DESDE" ]]; then
  echo "OK   chave ArcGIS vence em $VENCE (faltam $dias dias; lembrete a partir de $AVISO_DESDE)"
  exit 0
fi

if [ "$dias" -ge 0 ]; then
  echo "Lesankar LEMBRETE: a chave da ArcGIS (mapas do app e do painel) vence em $VENCE - faltam $dias dias."
else
  echo "Lesankar ALERTA: a chave da ArcGIS VENCEU em $VENCE (há $(( -dias )) dias). O mapa de ruas pode ter parado."
fi
echo "O que fazer: gerar chave nova no ArcGIS Location Platform, salvar em Documents\\lesankar-cofre\\CONTA-ARCGIS.txt"
echo "(linha API_KEY=), rodar colocar-chave.sh e atualizar VENCE/AVISO_DESDE em scripts/lembrete-chave-arcgis.sh."
exit 1
