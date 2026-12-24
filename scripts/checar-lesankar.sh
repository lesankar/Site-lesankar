#!/usr/bin/env bash
# Monitor Lesankar: confere se site, páginas legais, API e painel estão no ar e sem texto quebrado.
# Sai com código 1 se algo falhar (o GitHub Actions manda e-mail; no VPS, o cron avisa no WhatsApp).
#
# Variáveis opcionais para alerta no WhatsApp via CallMeBot (grátis, https://www.callmebot.com/blog/free-api-whatsapp-messages/):
#   WHATS_FONE=5511982631120   WHATS_APIKEY=123456
# 24/12/2026 (B4): aviso no CELULAR pelo ntfy (grátis, app "ntfy"): segredo NTFY_TOPICO = o nome do tópico assinado no app.
#   Só avisa com 2 FALHAS SEGUIDAS: se algo falha, confere tudo de novo depois de ESPERA_S segundos (padrão 120).
set -uo pipefail

UA='Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
FALHAS=()
checar() {
FALHAS=()

# formato: URL | texto que PRECISA aparecer | regex que NÃO pode aparecer
CHECKS=(
  "https://api.lesankar.com.br/privacidade|Política de Privacidade|^---|meta-viewport:|^title:"
  "https://api.lesankar.com.br/excluir-conta|exclusão|^---|meta-viewport:|^title:"
  "https://api.lesankar.com.br/painel|<|__NADA__"
  "https://www.lesankar.com.br/|Lesankar|Confirme se o plano|Sitewww|\*\*\*|montados a partir do que você passou"
)

for linha in "${CHECKS[@]}"; do
  url="${linha%%|*}"; resto="${linha#*|}"
  precisa="${resto%%|*}"; proibido="${resto#*|}"
  corpo="$(mktemp)"
  code=$(curl -sL --max-time 25 -A "$UA" -o "$corpo" -w '%{http_code}' "$url") || true; code=${code:-000}
  if [ "$code" != 200 ]; then
    FALHAS+=("$url respondeu HTTP $code")
  elif ! grep -qi -- "$precisa" "$corpo"; then
    FALHAS+=("$url sem o texto esperado ($precisa)")
  elif [ "$proibido" != "__NADA__" ] && grep -qE -- "$proibido" "$corpo"; then
    achado=$(grep -oE -- "$proibido" "$corpo" | head -1)
    FALHAS+=("$url com texto quebrado: '$achado'")
  else
    echo "OK   $url"
  fi
  rm -f "$corpo"
done

# Mapa (15/11/2026): as peças do mapa do app e do painel estão carregando?
# 1) /mapa/saude da API: teste do próprio servidor a cada 5 min (com a chave da Esri e o
#    mesmo "Referer" do app) + o que os celulares/painel relataram na última hora.
# 2) Enquanto não houver chave da Esri, baixa daqui mesmo uma peça de cada provedor de hoje
#    (OpenStreetMap e satélite da Esri sem chave), que podem cair sem aviso.
REF='https://lesankar.com.br/'
saude="$(mktemp)"
code=$(curl -s --max-time 25 -o "$saude" -w '%{http_code}' "https://api.lesankar.com.br/mapa/saude") || true; code=${code:-000}
if [ "$code" = 200 ]; then
  if grep -q '"ok":true' "$saude"; then echo "OK   mapa (saúde da API)"; else
    FALHAS+=("MAPA: as peças pararam de carregar - $(grep -oE '"problemas":\[[^]]+\]' "$saude" | head -3 | tr '\n' ' ')")
  fi
elif [ "$code" = 404 ]; then
  echo "--   /mapa/saude ainda não instalado na API (só o teste direto abaixo vale)"
else
  FALHAS+=("MAPA: /mapa/saude respondeu HTTP $code")
fi
if ! grep -q '"chave_esri":true' "$saude" 2>/dev/null; then
  for peca in "https://tile.openstreetmap.org/15/12139/18590.png|ruas (OpenStreetMap)" \
              "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/15/18590/12139|satélite (Esri sem chave)"; do
    url="${peca%%|*}"; nome="${peca#*|}"
    tipo=$(curl -s --max-time 20 -A 'Lesankar-monitor/1.0 (+https://www.lesankar.com.br)' -e "$REF" -o /dev/null -w '%{http_code} %{content_type}' "$url") || true; tipo=${tipo:-000 -}
    case "$tipo" in "200 image/"*) echo "OK   peça do mapa: $nome";; *) FALHAS+=("MAPA: peça de $nome não carregou ($tipo)");; esac
  done
fi
rm -f "$saude"

# portas dos rastreadores (só funciona onde há saída TCP livre, ex.: VPS ou GitHub Actions)
# 5023 GT06/J16, 5024 H02, 5030 porta única das outras marcas (tradutor, 24/12/2026)
for porta in 5023 5024 5030; do
  if timeout 8 bash -c "</dev/tcp/rastreio.lesankar.com.br/$porta" 2>/dev/null; then echo "OK   tcp $porta"; else FALHAS+=("porta $porta (rastreadores) fechada"); fi
done
}

checar
if [ ${#FALHAS[@]} -eq 0 ]; then echo "Tudo certo."; exit 0; fi
echo "1ª falha: $(printf '%s; ' "${FALHAS[@]}") - conferindo de novo em ${ESPERA_S:-120} s"
sleep "${ESPERA_S:-120}"
checar
if [ ${#FALHAS[@]} -eq 0 ]; then echo "Voltou sozinho na 2ª conferência: sem aviso."; exit 0; fi

MSG="Lesankar ALERTA: $(printf '%s; ' "${FALHAS[@]}")"
echo "$MSG"
if [ -n "${NTFY_TOPICO:-}" ]; then
  curl -s --max-time 20 -H "Title: Lesankar fora do ar" -H "Priority: high" -H "Tags: rotating_light" -d "$MSG" "https://ntfy.sh/${NTFY_TOPICO}" >/dev/null || true
fi
if [ -n "${WHATS_FONE:-}" ] && [ -n "${WHATS_APIKEY:-}" ]; then
  curl -s --max-time 20 -G "https://api.callmebot.com/whatsapp.php" \
    --data-urlencode "phone=$WHATS_FONE" --data-urlencode "apikey=$WHATS_APIKEY" --data-urlencode "text=$MSG" >/dev/null || true
fi
exit 1
