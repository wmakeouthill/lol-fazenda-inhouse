# LoL Fazenda Inhouse: rodar neste PC

Tudo local. Nada daqui fala com o servidor de produção, desde que você siga os comandos abaixo.

## Antes de começar

- **Docker Desktop** aberto.
- **Node.js 22** ou mais novo (`node -v`).
- **LoL aberto e logado**: é por ele que o app sabe quem você é.
- A pasta com o código. Os comandos usam `$repo`: em **cada janela nova** do PowerShell, defina antes o caminho dela:

  ```powershell
  $repo = 'C:\caminho\para\lol-fazenda-inhouse'
  ```

**Não use** `npm start` nem o app já instalado: os dois falam com a produção.

## 1. Banco, servidor e tela

No PowerShell:

```powershell
cd $repo
docker compose -p lol-dono -f docker-compose.dev.yml up -d --build
```

Na primeira vez demora alguns minutos. As migrações (criação das tabelas) rodam sozinhas quando o
servidor sobe. O banco é só seu: fica no volume `lol-dono_postgres_dev_data`.

Espere os dois responderem:

```powershell
Invoke-RestMethod http://localhost:8080/health
(Invoke-WebRequest http://localhost:4200 -UseBasicParsing).StatusCode
```

O segundo deve mostrar `200`. A tela leva um pouco mais que o servidor; se der erro, espere e repita.

Deu errado? Veja o que o servidor disse:

```powershell
docker compose -p lol-dono -f docker-compose.dev.yml logs --tail 50 backend-python
```

## 2. O app

Em **outra** janela do PowerShell:

```powershell
cd $repo\electron
npm ci
npm run electron:angular
```

`npm ci` só é preciso na primeira vez. Deixe a janela aberta enquanto usa o app.

## 3. Conferir que o app só fala com este PC

Com o app aberto:

```powershell
# com quem o app está conectado nas portas do sistema (deve ser só 127.0.0.1 ou ::1)
Get-NetTCPConnection -State Established -RemotePort 8080,50052,4200 -ErrorAction SilentlyContinue |
  Sort-Object RemoteAddress, RemotePort -Unique | Format-Table RemoteAddress, RemotePort

# nada deve aparecer aqui: é o endereço da produção
Get-NetTCPConnection -RemoteAddress 204.216.170.224 -ErrorAction SilentlyContinue
```

O app ainda busca imagens de campeões e fontes na internet (Riot e Google). Isso é normal e não passa
pelo seu servidor.

## Sem o bot do Discord (o normal no local)

Você não precisa de Discord para testar. No local o token do bot fica **vazio**, a tela mostra
"Discord não configurado" e a fila funciona sem ele. Sem o bot **não há**:

- conferência de quem está no canal de voz, nem a lista "Lobby Discord";
- canais de voz dos times, nem movimentação dos jogadores;
- comandos e mensagens no Discord.

Não coloque o token de produção, nem no `.env` nem na tela de configurações: dois bots ligariam ao mesmo tempo.

**Opcional, para testar o Discord:** crie um segundo bot num servidor de Discord só de teste e, antes do
passo 1, defina `$env:DEV_DISCORD_BOT_TOKEN` com o token dele nessa janela (o compose local não lê
`DISCORD_BOT_TOKEN`). Com bot, cada jogador precisa se vincular e estar no canal de voz para entrar na fila.

## Experimentar sozinho (com robôs)

Só quem é administrador vê o botão de robôs. Para se colocar na lista, troque `SeuNome#TAG` pelo seu
nome do LoL (deve responder `UPDATE 1`):

```powershell
cd $repo
docker compose -p lol-dono -f docker-compose.dev.yml exec postgres psql -U postgres -d lol_matchmaking -c "update settings set value = (value::jsonb || to_jsonb('SeuNome#TAG'::text))::text where settings_key = 'special_users'"
```

Depois, no app:

1. **Fila** → **Entrar na Fila Discord** (o nome do botão não mudou) → escolha as duas rotas → **Entrar na Fila**.
2. **Configurações** → **Ferramentas de Desenvolvimento** → clique 9 vezes em **Adicionar Bot à Fila**.
3. Espere a janela da partida e clique em **Aceitar**.
4. No draft, os robôs jogam sozinhos. Na sua vez: **Selecionar Campeão** → escolha → **Confirmar**.
5. No fim do draft, clique em **Confirmar Draft Final**. O prazo é de 5 minutos: se passar, a partida é
   cancelada e os robôs voltam para a fila.
6. Na partida em andamento, em **Encerrar por voto**, clique em **Votar** no time vencedor e confirme.
   Como administrador, seu voto decide sozinho. Seu MMR e suas vitórias mudam na hora.

## Desligar sem apagar nada

Feche a janela do app. Depois:

```powershell
cd $repo
docker compose -p lol-dono -f docker-compose.dev.yml stop
```

Para ligar de novo, repita o passo 1 (sem demora desta vez). **Não use `down -v`**: o `-v` apaga o banco.

Se você usa `$env:LOL_BIND` (outros PCs) ou `$env:DEV_DISCORD_BOT_TOKEN`, defina de novo **antes** de repetir
o passo 1: eles só valem na janela em que foram digitados. Sem eles, o servidor volta a atender só este PC
(os outros caem sem aviso) e sobe sem o bot.

## Outros PCs

`localhost` só serve neste PC. Para 10 a 30 pessoas jogarem, **decida você** como expor este servidor;
nada foi aberto em porta, firewall ou roteador.

O que os outros precisam:

1. **Um endereço que alcance este PC**: o IP na rede local (`ipconfig`, linha IPv4) ou o de uma VPN.
2. **Três portas liberadas neste PC**: `8080` (servidor), `50052` (avisos em tempo real) e `4200` (tela).
3. **Aqui no servidor**, subir aceitando conexões de fora:

   ```powershell
   $env:LOL_BIND = '0.0.0.0'
   docker compose -p lol-dono -f docker-compose.dev.yml up -d
   ```

4. **Em cada PC**, com o **Node.js 22** ou mais novo instalado e a pasta `electron` do código, o app apontando
   para o endereço (troque `192.168.0.10`):

   ```powershell
   $env:ELECTRON_FRONTEND_URL = 'http://192.168.0.10:4200'
   $env:ELECTRON_BACKEND_URL = 'http://192.168.0.10:8080'
   cd <pasta do app>\electron
   npm ci    # só na primeira vez
   npx electron .
   ```

   Com o app instalado, as mesmas duas variáveis podem ir no arquivo `app-config.json`, na pasta
   `resources` da instalação.

**Atenção:** este é um ambiente de desenvolvimento, com senha de banco padrão, e o servidor confia no
nome que o app informa. Use só numa rede em que você confia, nunca aberto na internet.

## O que já foi testado

Numa pasta nova, com banco vazio, sem token de Discord e com um LoL de mentira: subir pela primeira vez (cerca de
3 minutos), o app falando só com este PC, fila com 9 robôs, aceite, draft, partida e voto, e desligar e ligar de
novo sem perder os dados. A seção "Outros PCs" **não** foi testada com outro computador.
