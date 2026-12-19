#!/usr/bin/env python3
"""Robô de postagens da Lesankar no Instagram (grátis, API oficial do Instagram).

Lê instagram-agenda/agenda.json e publica o que já passou do horário (hora de São Paulo).
O que já foi publicado fica em instagram-agenda/publicados.json (nunca posta duas vezes).

Item da agenda:
  {"id": "reel-53", "quando": "2026-12-13 18:00", "tipo": "post|reel|story|carrossel",
   "midia": ["arquivo.jpg"]   (arquivos em midia/instagram do site, ou URLs https),
   "capa": "capa.jpg" (opcional, só reel), "legenda": "texto com #hashtags"}

Reels: o vídeo precisa seguir a especificação da Meta (H.264, AAC 48 kHz até 128 kbps,
sem B-frames, moov no começo). Prepare cada reel novo com scripts/preparar_reel.sh.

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
# Reels: a Meta recusa reels (erro 2207085) pela chave do usuário do sistema. Com IG_REELS_TOKEN
# (chave do login do Instagram, gerada no painel do app) os reels vão por graph.instagram.com.
# A chave dura 60 dias: o robô renova a cada 7 dias e guarda criptografada em reels.enc.
CHAVE_REELS = os.path.join(PASTA, "reels.enc")
API_IG = "https://graph.instagram.com/v25.0"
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
    esperar_pronto(r["id"], tok, minutos=20 if eh_video(nome) else 15)
    return r["id"]


def reel_enviando_arquivo(uid, tok, nome, extra):
    """Envia o vídeo direto para a Meta (upload resumable) em vez de pedir para ela baixar do site.
    Buscar pelo link dava 'Erro interno genérico' (2207085) nos reels."""
    with urllib.request.urlopen(url_midia(nome), timeout=300) as r:
        dados = r.read()
    c = chamar("POST", f"/{uid}/media", access_token=tok, upload_type="resumable", **extra)
    up = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v25.0/{c['id']}"
    req = urllib.request.Request(up, data=dados, method="POST", headers={
        "Authorization": "OAuth " + tok, "offset": "0", "file_size": str(len(dados))})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Meta recusou o envio do vídeo {e.code}: "
                           + e.read().decode(errors="replace").replace(tok, "***")) from None
    esperar_pronto(c["id"], tok, minutos=20)
    return c["id"]


def chave_reels():
    """Chave do login do Instagram para reels (ou None). Renova a cada 7 dias."""
    mudou = False
    if os.path.exists(CHAVE_REELS):
        with open(CHAVE_REELS, "rb") as f:
            c = json.loads(openssl(["-d"], f.read()))
    else:
        mudou = True
        tok = os.environ.get("IG_REELS_TOKEN", "").strip()
        if not tok:
            return None
        c = {"token": tok, "renovado": "2000-01-01"}
    if (agora().date() - dt.date.fromisoformat(c["renovado"][:10])).days >= 7:
        try:
            r = chamar("GET", "https://graph.instagram.com/refresh_access_token",
                       grant_type="ig_refresh_token", access_token=c["token"])
            c = {"token": r["access_token"], "renovado": agora().date().isoformat()}
            mudou = True
            print("Chave dos reels renovada (vale mais 60 dias).")
        except Exception as e:  # noqa: BLE001
            print("Aviso: não consegui renovar a chave dos reels agora:", e)
    if mudou:
        with open(CHAVE_REELS, "wb") as f:
            f.write(openssl([], json.dumps(c).encode()))
    return c["token"]


def publicar_reel_login_instagram(rtok, item, tentativa):
    """Publica o reel pela API do login do Instagram (graph.instagram.com)."""
    global API
    antigo, API = API, API_IG
    try:
        uid = chamar("GET", "/me", fields="user_id", access_token=rtok)["user_id"]
        extra = {"media_type": "REELS", "caption": item.get("legenda", ""), "share_to_feed": "true"}
        if item.get("capa") and tentativa < 2:
            extra["cover_url"] = url_midia(item["capa"])
        cid = container(uid, rtok, item["midia"][0], **extra)
        return publicar_container(uid, rtok, cid)
    finally:
        API = antigo


def publicar(uid, tok, item, tentativa=0):
    tipo, midia = item["tipo"], item["midia"]
    if tipo == "reel":
        rtok = chave_reels()
        if rtok:
            return publicar_reel_login_instagram(rtok, item, tentativa)
    leg = item.get("legenda", "")
    if tipo == "post":
        cid = container(uid, tok, midia[0], caption=leg)
    elif tipo == "reel":
        extra = {"media_type": "REELS", "caption": leg, "share_to_feed": "true"}
        if item.get("capa") and tentativa < 2:  # na última tentativa vai sem a capa
            extra["cover_url"] = url_midia(item["capa"])
        cid = reel_enviando_arquivo(uid, tok, midia[0], extra)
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
    return publicar_container(uid, tok, cid)


def publicar_container(uid, tok, cid, esperas=(60, 180)):
    """Publica um container pronto. A Meta às vezes responde "Fatal" (2207085) num reel já pronto,
    pedindo para tentar mais tarde: tenta de novo o MESMO container (nunca duplica, porque um
    container só pode ser publicado uma vez) e confere se ele não saiu mesmo com o erro."""
    for n in range(len(esperas) + 1):
        try:
            return chamar("POST", f"/{uid}/media_publish", creation_id=cid,
                          access_token=tok)["id"]
        except RuntimeError as e:
            erro = e
        try:
            st = chamar("GET", f"/{cid}", fields="status_code", access_token=tok).get("status_code")
        except Exception:  # noqa: BLE001
            st = None
        if st == "PUBLISHED":  # saiu apesar do erro: não posta de novo
            print("  a Meta deu erro, mas o container já aparece como publicado")
            return cid
        if n < len(esperas):
            print(f"  publicar falhou ({str(erro)[:160]}); tentando o mesmo container em {esperas[n]}s")
            time.sleep(esperas[n])
    raise RuntimeError(f"ao publicar (container pronto {cid}): {erro}")


def container_carrossel(uid, tok, filhos, leg):
    r = chamar("POST", f"/{uid}/media", media_type="CAROUSEL", children=",".join(filhos),
               caption=leg, access_token=tok)
    esperar_pronto(r["id"], tok)
    return r["id"]


# ---------------- Facebook (página da Lesankar) ----------------
# Com FB_PAGE_ID definido, o robô publica a mesma agenda na página do Facebook.
# Precisa que a chave (usuário do sistema) tenha a página e as permissões
# pages_manage_posts + pages_read_engagement. Sem isso, só avisa e segue (não dá erro).
FB_PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
FB = "https://graph.facebook.com/v25.0"


FB_GUARDADA = os.path.join(PASTA, "facebook.enc")


def fb_chave_pagina(tok):
    """Chave de publicação da página. Ordem: chave já guardada (não expira) -> segredo FB_TOKEN
    (chave do Rhamon, admin da página, gerada no Graph API Explorer) -> chave do usuário do sistema."""
    if os.path.exists(FB_GUARDADA):
        with open(FB_GUARDADA, "rb") as f:
            c = json.loads(openssl(["-d"], f.read()))
        try:
            if c.get("pagina") != FB_PAGE_ID:
                raise RuntimeError("chave guardada é de outra página")
            r = chamar("GET", f"{FB}/{FB_PAGE_ID}", fields="name", access_token=c["token"])
            return c["token"], r.get("name")
        except Exception as e:  # noqa: BLE001
            print("Facebook: chave guardada não serve mais:", str(e)[:200])
    erros = []
    for origem in (os.environ.get("FB_TOKEN", "").strip(), tok):
        if not origem:
            continue
        try:
            r = chamar("GET", f"{FB}/{FB_PAGE_ID}", fields="access_token,name", access_token=origem)
        except Exception as e:  # noqa: BLE001
            erros.append(str(e)[:200]); continue
        if "access_token" in r:
            # chave de página tirada de uma chave de usuário longa não expira: guarda criptografada
            with open(FB_GUARDADA, "wb") as f:
                f.write(openssl([], json.dumps({"token": r["access_token"], "pagina": FB_PAGE_ID}).encode()))
            return r["access_token"], r.get("name")
        erros.append("sem access_token da página")
    raise RuntimeError("a chave ainda não tem acesso de publicação à página: " + " | ".join(erros))


def fb_reel(ptok, url, leg):
    r = chamar("POST", f"{FB}/{FB_PAGE_ID}/video_reels", upload_phase="start", access_token=ptok)
    vid = r["video_id"]
    req = urllib.request.Request(r.get("upload_url") or f"https://rupload.facebook.com/video-upload/v25.0/{vid}",
                                 data=b"", method="POST",
                                 headers={"Authorization": "OAuth " + ptok, "file_url": url})
    try:
        with urllib.request.urlopen(req, timeout=300) as x:
            x.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Facebook recusou o envio do vídeo {e.code}: "
                           + e.read().decode(errors="replace").replace(ptok, "***")) from None
    fim = time.time() + 15 * 60
    while True:
        st = chamar("GET", f"{FB}/{vid}", fields="status", access_token=ptok).get("status", {})
        if st.get("uploading_phase", {}).get("status") == "complete" or st.get("video_status") in ("ready", "upload_complete"):
            break
        if st.get("video_status") == "error":
            raise RuntimeError(f"Facebook recusou o vídeo: {st}")
        if time.time() > fim:
            raise RuntimeError("Facebook demorou demais para receber o vídeo")
        time.sleep(10)
    chamar("POST", f"{FB}/{FB_PAGE_ID}/video_reels", upload_phase="finish", video_id=vid,
           video_state="PUBLISHED", description=leg, access_token=ptok)
    return vid


def fb_publicar(ptok, item):
    tipo, midia, leg = item["tipo"], item["midia"], item.get("legenda", "")
    if tipo == "reel":
        return fb_reel(ptok, url_midia(midia[0]), leg)
    if tipo == "post":
        return chamar("POST", f"{FB}/{FB_PAGE_ID}/photos", url=url_midia(midia[0]), message=leg,
                      access_token=ptok)["id"]
    if tipo == "carrossel":
        fotos = [chamar("POST", f"{FB}/{FB_PAGE_ID}/photos", url=url_midia(m), published="false",
                        access_token=ptok)["id"] for m in midia[:10] if not eh_video(m)]
        anexos = {f"attached_media[{i}]": json.dumps({"media_fbid": f}) for i, f in enumerate(fotos)}
        return chamar("POST", f"{FB}/{FB_PAGE_ID}/feed", message=leg, access_token=ptok, **anexos)["id"]
    if tipo == "story":
        if eh_video(midia[0]):
            raise RuntimeError("story em vídeo no Facebook ainda não suportado")
        foto = chamar("POST", f"{FB}/{FB_PAGE_ID}/photos", url=url_midia(midia[0]), published="false",
                      access_token=ptok)["id"]
        return chamar("POST", f"{FB}/{FB_PAGE_ID}/photo_stories", photo_id=foto,
                      access_token=ptok).get("post_id", foto)
    raise RuntimeError(f"tipo desconhecido: {tipo}")


def fb_rodar(tok, agenda, feitos, teste=False):
    if not FB_PAGE_ID:
        return 0
    try:
        ptok, nome = fb_chave_pagina(tok)
    except Exception as e:  # noqa: BLE001
        print("Facebook: ainda sem acesso à página, pulando.", str(e)[:300])
        return 0
    print(f"Página do Facebook conectada: {nome}")
    if teste:
        return 0
    falhas = 0
    for item in sorted(agenda, key=lambda i: i["quando"]):
        k = "fb:" + item["id"]
        if feitos.get(k, {}).get("ok"):
            continue
        quando = dt.datetime.strptime(item["quando"], "%Y-%m-%d %H:%M").replace(tzinfo=SP)
        if quando > agora() or agora() - quando > dt.timedelta(hours=ATRASO_MAX_H):
            continue
        tentativas = feitos.get(k, {}).get("tentativas", 0)
        if tentativas >= 3:
            continue
        print(f"Facebook: publicando {item['id']} ({item['tipo']})…")
        try:
            pid = fb_publicar(ptok, item)
            feitos[k] = {"ok": True, "post_id": pid, "em": agora().strftime("%Y-%m-%d %H:%M")}
            print("  publicado:", pid)
        except Exception as e:  # noqa: BLE001
            falhas += 1
            feitos[k] = {"ok": False, "erro": str(e)[:500].replace(ptok, "***"), "tentativas": tentativas + 1}
            print("  ERRO:", str(e).replace(ptok, "***"))
        gravar_json(FEITOS, feitos)
    return falhas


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
        fb_rodar(tok, [], {}, teste=True)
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
            mid = publicar(uid, tok, item, tentativas)
            feitos[item["id"]] = {"ok": True, "media_id": mid,
                                  "em": agora().strftime("%Y-%m-%d %H:%M")}
            print("  publicado:", mid)
        except Exception as e:  # noqa: BLE001
            falhas += 1
            feitos[item["id"]] = {"ok": False, "erro": str(e)[:500], "tentativas": tentativas + 1}
            print("  ERRO:", e)
        gravar_json(FEITOS, feitos)
    falhas += fb_rodar(tok, agenda, feitos)
    if falhas:
        sys.exit(f"{falhas} item(ns) com erro: veja instagram-agenda/publicados.json")


if __name__ == "__main__":
    main()
