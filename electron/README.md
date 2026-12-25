# App do LoL Fazenda Inhouse (Electron)

O app de PC: abre a tela, conversa com o cliente do LoL e com o servidor.

Para subir banco, servidor, tela e app no próprio PC, sem falar com a produção: [rodar neste PC](../docs/rodar-local.md).

| Comando (nesta pasta) | O que faz |
| --- | --- |
| `npm ci` | instala o que o app precisa |
| `npm run electron:angular` (ou `npm run dev`) | app local: tela em `localhost:4200`, servidor em `localhost:8080` e gRPC em `localhost:50052` |
| `npm start` | app como o instalado: **fala com o servidor de produção** |
| `npm test` | testes |
| `npm run build:win` | gera o instalador |

O endereço vem das variáveis `ELECTRON_FRONTEND_URL` (tela) e `ELECTRON_BACKEND_URL` ou `BACKEND_URL`
(servidor; o gRPC usa o mesmo nome de máquina, porta 50052). Sem nenhuma, vale o endereço de produção.
No app instalado, elas também podem vir do `app-config.json` ao lado do programa.
