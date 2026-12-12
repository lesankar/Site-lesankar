#!/usr/bin/env python3
"""Robô de postagens da Lesankar no Instagram (grátis, API oficial do Instagram).

Lê instagram-agenda/agenda.json e publica o que já passou do horário (hora de São Paulo).
O que já foi publicado fica em instagram-agenda/publicados.json (nunca posta duas vezes).

Item da agenda:
  {"id": "reel-53", "quando": "2026-12-13 18:00", "tipo": "post|reel|story|carrossel",
   "midia": ["arquivo.jpg"]   (arquivos em midia/instagram do site, ou URLs https),
   "capa": "capa.jpg" (opcional, só reel), "legenda": "texto com #hashtags"}

Chave de acesso: só UM segredo no GitHub, IG_TOKEN (a chave que o painel da Meta gera).
O robô renova a chave sozinho a cada 7 dias (cada uma vale 60 dias) e guarda a chave nova
criptografada em instagram-agenda/chave.enc, usando o IG_TOKEN original como senha.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Com IG_USER_ID (chave permanente de usuário do sistema, login do Facebook) usa graph.facebook.com;
# sem ele, usa a chave de 60 dias do login do Instagram (graph.instagram.com).
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
API = "https://graph.facebook.com/v25.0" if IG_USER_ID else "https://graph.instagram.com/v25.0"
SITE = "https://www.lesankar.com.br/midia/instagram/"
PASTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "instagram-agenda")
AGENDA = os.path.join(PASTA, "agenda.json")
FEITOS = os.path.join(PASTA, "publicados.json")
CHAVE = os.path.join(PASTA, "chave.enc")
SP = dt.timezone(dt.timedelta(hours=-3))  # São Paulo (sem horário de verão)
ATRASO_MAX_H = 36  # se o robô ficou parado mais que isso, não posta coisa velha


def agora():
    return dt.datetime.now(SP)


def chamar(metodo, caminho, **params):
    url = caminho if caminho.startswith("http") else API + caminho
    dados = urllib.parse.urlencode(params).encode()
    if metodo == "GET":
        req = urllib.request.Request(url + "?" + dados.decode())
    else:
        req = urllib.request.Request(url, data=dados, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        corpo = e.read().decode(errors="replace")
        corpo = corpo.replace(params.get("access_token", "@@"), "***")
        raise RuntimeError(f"Instagram respondeu {e.code}: {corpo}") from None


def ler_json(caminho, padrao):
    if not os.path.exists(caminho):
        return padrao
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def gravar_json(caminho, dados):
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        f.write("\n")


def openssl(args, entrada):
    senha = os.environ.get("IG_SENHA") or os.environ["IG_TOKEN"].strip()
    p = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A",
                        "-pass", "env:CHAVE_SENHA"] + args, input=entrada, capture_output=True,
                       env={**os.environ, "CHAVE_SENHA": senha})
    if p.returncode:
        raise RuntimeError("Falha ao (de)criptografar a chave: " + p.stderr.decode())
    return p.stdout


def carregar_chave():
    if os.path.exists(CHAVE):
        with open(CHAVE, "rb") as f:
            return json.loads(openssl(["-d"], f.read()))
    tok = os.environ.get("IG_TOKEN", "").strip()
    if not tok:
        print("Ainda sem chave (segredo IG_TOKEN). Nada a fazer.")
        sys.exit(0)
    return {"token": tok, "renovado": agora().date().isoformat()}


def salvar_chave(c):
    with open(CHAVE, "wb") as f:
        f.write(openssl([], json.dumps(c).encode()))


def renovar(c):
    if IG_USER_ID:  # chave de usuário do sistema não expira
        return c
    ultimo = dt.date.fromisoformat(c["renovado"][:10])
    if (agora().date() - ultimo).days < 7:
        return c
    try:
        r = chamar("GET", "https://graph.instagram.com/refresh_access_token",
                   grant_type="ig_refresh_token", access_token=c["token"])
    except Exception as e:  # noqa: BLE001  tenta de novo na próxima rodada
        print("Aviso: não consegui renovar a chave agora:", e)
        return c
    c = {"token": r["access_token"], "renovado": agora().date().isoformat()}
    salvar_chave(c)
    print("Chave renovada (vale mais 60 dias).")
    return c


def url_midia(nome):
    return nome if nome.startswith("http") else SITE + urllib.parse.quote(nome)


def esperar_pronto(cid, tok, minutos=15):
    fim = time.time() + minutos * 60
    while time.time() < fim:
        r = chamar("GET", f"/{cid}", fields="status_code,status", access_token=tok)
        s = r.get("status_code")
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram recusou a mídia: {r.get('status')}")
        time.sleep(10)
    raise RuntimeError("Instagram demorou demais para processar a mídia")


def eh_video(nome):
    return nome.lower().split("?")[0].endswith((".mp4", ".mov"))


def container(uid, tok, nome, **extra):
    chave = "video_url" if eh_video(nome) else "image_url"
    r = chamar("POST", f"/{uid}/media", access_token=tok, **{chave: url_midia(nome)}, **extra)
    esperar_pronto(r["id"], tok)
    return r["id"]


def publicar(uid, tok, item):
    tipo, midia = item["tipo"], item["midia"]
    leg = item.get("legenda", "")
    if tipo == "post":
        cid = container(uid, tok, midia[0], caption=leg)
    elif tipo == "reel":
        extra = {"media_type": "REELS", "caption": leg, "share_to_feed": "true"}
        if item.get("capa"):
            extra["cover_url"] = url_midia(item["capa"])
        cid = container(uid, tok, midia[0], **extra)
    elif tipo == "story":
        cid = container(uid, tok, midia[0], media_type="STORIES")
    elif tipo == "carrossel":
        filhos = []
        for m in midia[:10]:
            extra = {"is_carousel_item": "true"}
            if eh_video(m):
                extra["media_type"] = "VIDEO"
            filhos.append(container(uid, tok, m, **extra))
        cid = container_carrossel(uid, tok, filhos, leg)
    else:
        raise RuntimeError(f"tipo desconhecido: {tipo}")
    r = chamar("POST", f"/{uid}/media_publish", creation_id=cid, access_token=tok)
    return r["id"]


def container_carrossel(uid, tok, filhos, leg):
    r = chamar("POST", f"/{uid}/media", media_type="CAROUSEL", children=",".join(filhos),
               caption=leg, access_token=tok)
    esperar_pronto(r["id"], tok)
    return r["id"]


def main():
    teste = "--teste" in sys.argv
    c = renovar(carregar_chave())
    tok = c["token"]
    if IG_USER_ID:
        eu = chamar("GET", f"/{IG_USER_ID}", fields="username", access_token=tok)
        uid = IG_USER_ID
    else:
        eu = chamar("GET", "/me", fields="user_id,username", access_token=tok)
        uid = eu["user_id"]
    print(f"Conta conectada: @{eu.get('username')}")
    if not IG_USER_ID and not os.path.exists(CHAVE):
        salvar_chave({"token": tok, "renovado": c["renovado"]})
    if teste:
        lim = chamar("GET", f"/{uid}/content_publishing_limit", fields="quota_usage,config",
                     access_token=tok)
        print("Teste ok. Uso das últimas 24h:", json.dumps(lim.get("data", lim)))
        return
    agenda = ler_json(AGENDA, [])
    feitos = ler_json(FEITOS, {})
    falhas = 0
    for item in sorted(agenda, key=lambda i: i["quando"]):
        if item["id"] in feitos and feitos[item["id"]].get("ok"):
            continue
        quando = dt.datetime.strptime(item["quando"], "%Y-%m-%d %H:%M").replace(tzinfo=SP)
        if quando > agora():
            continue
        if agora() - quando > dt.timedelta(hours=ATRASO_MAX_H):
            if item["id"] not in feitos:
                feitos[item["id"]] = {"ok": False, "erro": "horário passou faz tempo, pulei"}
            continue
        tentativas = feitos.get(item["id"], {}).get("tentativas", 0)
        if tentativas >= 3:
            continue
        print(f"Publicando {item['id']} ({item['tipo']}, {item['quando']})…")
        try:
            mid = publicar(uid, tok, item)
            feitos[item["id"]] = {"ok": True, "media_id": mid,
                                  "em": agora().strftime("%Y-%m-%d %H:%M")}
            print("  publicado:", mid)
        except Exception as e:  # noqa: BLE001
            falhas += 1
            feitos[item["id"]] = {"ok": False, "erro": str(e)[:500], "tentativas": tentativas + 1}
            print("  ERRO:", e)
        gravar_json(FEITOS, feitos)
    if falhas:
        sys.exit(f"{falhas} item(ns) com erro: veja instagram-agenda/publicados.json")


if __name__ == "__main__":
    main()
