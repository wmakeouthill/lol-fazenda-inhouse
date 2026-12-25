"use strict";
// Onde o LoL está, com quem o app fala e o que a tela pode pedir a ele.
const fs = require("node:fs");
const https = require("node:https");
const path = require("node:path");

// D9 (E209): a página só pede isto, e só com GET
const DA_TELA = [
  /^\/lol-summoner\/v1\/current-summoner$/,
  /^\/lol-gameflow\/v1\/gameflow-phase$/,
  /^\/lol-match-history\/v1\/products\/lol\/current-summoner\/matches$/,
  /^\/lol-match-history\/v1\/games\/\d+$/,
];

const daTela = (pathname, method) =>
  typeof pathname === "string" && (method || "GET") === "GET" && DA_TELA.some((r) => r.test(pathname));

// E211: a lista é uma só. A Riot anota onde instalou; as pastas fixas são a reserva.
function pastasDoLol(configurada, env = process.env) {
  const riot = path.join(env.ProgramData || "C:/ProgramData", "Riot Games");
  const ficha = path.join(riot, "Metadata", "league_of_legends.live", "league_of_legends.live.product_settings.yaml");
  const anotadas = (ler) => {
    try {
      return ler().filter(Boolean);
    } catch {
      return []; // sem o arquivo, ou ilegível: vale o resto
    }
  };
  return [
    configurada,
    ...anotadas(() => [fs.readFileSync(ficha, "utf8").match(/^product_install_full_path:\s*"?([^"\r\n]+)/m)?.[1]]),
    ...anotadas(() =>
      Object.keys(JSON.parse(fs.readFileSync(path.join(riot, "RiotClientInstalls.json"), "utf8")).associated_client)
        .filter((pasta) => pasta.includes("League of Legends"))
    ),
    ...[..."CDEFG"].map((disco) => `${disco}:/Riot Games/League of Legends`),
    env.LOCALAPPDATA && path.join(env.LOCALAPPDATA, "Riot Games", "League of Legends"),
  ].filter(Boolean);
}

// shortcut: um PID reaproveitado pelo Windows passa por LoL aberto; sozinha, a sobra dá conexão recusada.
// Com o LoL aberto junto, ganha o lockfile mais novo (E371).
function vivo(pid) {
  if (!(pid > 0)) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === "EPERM"; // existe, só não é nosso (LoL aberto como administrador)
  }
}

// E210: sobra de um LoL que já fechou não vale. Formato: nome:pid:porta:senha:protocolo
function lerLockfile(pastas) {
  let achado = null;
  let data = -Infinity;
  for (const pasta of pastas) {
    const arquivo = path.join(pasta, "lockfile");
    try {
      const [, pid, port, password, protocol] = fs.readFileSync(arquivo, "utf8").trim().split(":");
      const gravado = fs.statSync(arquivo).mtimeMs;
      if (protocol && gravado > data && vivo(Number(pid))) {
        achado = { arquivo, host: "127.0.0.1", port: Number(port), password, protocol };
        data = gravado;
      }
    } catch {
      // não existe ou não deu para ler: a próxima
    }
  }
  return achado;
}

// E225: raiz pública da Riot (static.developer.riotgames.com/docs/lol/riotgames.pem). Fica aqui porque
// o .gitignore ignora *.pem: o arquivo solto não iria no commit nem no instalador.
const RAIZ_DA_RIOT = `-----BEGIN CERTIFICATE-----
MIIEIDCCAwgCCQDJC+QAdVx4UDANBgkqhkiG9w0BAQUFADCB0TELMAkGA1UEBhMC
VVMxEzARBgNVBAgTCkNhbGlmb3JuaWExFTATBgNVBAcTDFNhbnRhIE1vbmljYTET
MBEGA1UEChMKUmlvdCBHYW1lczEdMBsGA1UECxMUTG9MIEdhbWUgRW5naW5lZXJp
bmcxMzAxBgNVBAMTKkxvTCBHYW1lIEVuZ2luZWVyaW5nIENlcnRpZmljYXRlIEF1
dGhvcml0eTEtMCsGCSqGSIb3DQEJARYeZ2FtZXRlY2hub2xvZ2llc0ByaW90Z2Ft
ZXMuY29tMB4XDTEzMTIwNDAwNDgzOVoXDTQzMTEyNzAwNDgzOVowgdExCzAJBgNV
BAYTAlVTMRMwEQYDVQQIEwpDYWxpZm9ybmlhMRUwEwYDVQQHEwxTYW50YSBNb25p
Y2ExEzARBgNVBAoTClJpb3QgR2FtZXMxHTAbBgNVBAsTFExvTCBHYW1lIEVuZ2lu
ZWVyaW5nMTMwMQYDVQQDEypMb0wgR2FtZSBFbmdpbmVlcmluZyBDZXJ0aWZpY2F0
ZSBBdXRob3JpdHkxLTArBgkqhkiG9w0BCQEWHmdhbWV0ZWNobm9sb2dpZXNAcmlv
dGdhbWVzLmNvbTCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEBAKoJemF/
6PNG3GRJGbjzImTdOo1OJRDI7noRwJgDqkaJFkwv0X8aPUGbZSUzUO23cQcCgpYj
21ygzKu5dtCN2EcQVVpNtyPuM2V4eEGr1woodzALtufL3Nlyh6g5jKKuDIfeUBHv
JNyQf2h3Uha16lnrXmz9o9wsX/jf+jUAljBJqsMeACOpXfuZy+YKUCxSPOZaYTLC
y+0GQfiT431pJHBQlrXAUwzOmaJPQ7M6mLfsnpHibSkxUfMfHROaYCZ/sbWKl3lr
ZA9DbwaKKfS1Iw0ucAeDudyuqb4JntGU/W0aboKA0c3YB02mxAM4oDnqseuKV/CX
8SQAiaXnYotuNXMCAwEAATANBgkqhkiG9w0BAQUFAAOCAQEAf3KPmddqEqqC8iLs
lcd0euC4F5+USp9YsrZ3WuOzHqVxTtX3hR1scdlDXNvrsebQZUqwGdZGMS16ln3k
WObw7BbhU89tDNCN7Lt/IjT4MGRYRE+TmRc5EeIXxHkQ78bQqbmAI3GsW+7kJsoO
q3DdeE+M+BUJrhWorsAQCgUyZO166SAtKXKLIcxa+ddC49NvMQPJyzm3V+2b1roP
SvD2WV8gRYUnGmy/N0+u6ANq5EsbhZ548zZc+BI4upsWChTLyxt2RxR7+uGlS1+5
EcGfKZ+g024k/J32XP4hdho7WYAS2xMiV83CfLR/MNi8oSMaVQTdKD8cpgiWJk3L
XWehWA==
-----END CERTIFICATE-----
`;

// só certificado emitido por ela; o nome não é conferido porque o endereço é sempre 127.0.0.1
const agente = new https.Agent({ ca: RAIZ_DA_RIOT, checkServerIdentity: () => undefined });

module.exports = { agente, daTela, lerLockfile, pastasDoLol };
