const grpc = require('@grpc/grpc-js');
const protoLoader = require('@grpc/proto-loader');
const path = require('path');
const { app } = require('electron');

class GrpcManager {
  constructor() {
    this.client = null;
    this.stream = null;
    this.isConnected = false;
    this.reconnectTimer = null;
    this.backendUrl = 'localhost:50052'; // Default gRPC port

    // Protos path base
    this.protoBaseDir = path.join(__dirname, '..', '..', 'protos', 'lol_fazenda', 'gateway', 'v1');
    this.definitions = null;
    this.protoDescriptor = null;
  }

  init(backendUrl) {
    if (backendUrl) {
      // Remove protocol if present (grpc://)
      this.backendUrl = backendUrl.replace(/^grpc:\/\//, '');
    }

    console.log(`[GrpcManager] Initializing gRPC client...`);

    try {
      const protoFiles = [
        path.join(this.protoBaseDir, 'session.proto'),
        path.join(this.protoBaseDir, 'queue.proto'),
        path.join(this.protoBaseDir, 'match.proto'),
        path.join(this.protoBaseDir, 'draft.proto'),
        path.join(this.protoBaseDir, 'game.proto'),
        path.join(this.protoBaseDir, 'discord.proto'),
        path.join(this.protoBaseDir, 'lcu.proto')
      ];

      this.definitions = protoLoader.loadSync(protoFiles, {
        keepCase: true,
        longs: String,
        enums: String,
        defaults: true,
        oneofs: true,
        includeDirs: [
          path.join(__dirname, '..', '..', 'protos') // Include base directory for imports
        ]
      });

      this.protoDescriptor = grpc.loadPackageDefinition(this.definitions);
      console.log('[GrpcManager] Protos loaded successfully');

      this.connect();
    } catch (error) {
      console.error('[GrpcManager] Failed to load protos:', error);
    }
  }

  connect() {
    if (this.client) {
      this.client.close();
    }

    console.log(`[GrpcManager] Connecting to gRPC server at ${this.backendUrl}...`);

    const SessionService = this.protoDescriptor.lol_fazenda.gateway.v1.SessionService;
    this.client = new SessionService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );


    const QueueService = this.protoDescriptor.lol_fazenda.gateway.v1.QueueService;
    this.queueClient = new QueueService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    const MatchService = this.protoDescriptor.lol_fazenda.gateway.v1.MatchService;
    this.matchClient = new MatchService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    const DraftService = this.protoDescriptor.lol_fazenda.gateway.v1.DraftService;
    this.draftClient = new DraftService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    const GameService = this.protoDescriptor.lol_fazenda.gateway.v1.GameService;
    this.gameClient = new GameService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    const DiscordService = this.protoDescriptor.lol_fazenda.gateway.v1.DiscordService;
    this.discordClient = new DiscordService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    const LcuProxyService = this.protoDescriptor.lol_fazenda.gateway.v1.LcuProxyService;
    this.lcuClient = new LcuProxyService(
      this.backendUrl,
      grpc.credentials.createInsecure()
    );

    // Initial heartbeat to verify connection
    this.startHeartbeatLoop();
  }

  startStream(summonerName, customSessionId, onData) {
    if (!this.client || !this.isConnected) {
      console.warn('[GrpcManager] Cannot start stream: Client not connected');
      // Retry later?
      return;
    }

    if (this.stream) {
      console.log('[GrpcManager] Stream already open, closing...');
      this.stream.cancel();
    }

    this.openStream(
      summonerName,
      customSessionId,
      (event) => {
        // On Data
        if (onData) onData(event);
      },
      () => {
        // On End
        console.log('[GrpcManager] Stream ended by server');
        this.stream = null;
      },
      (err) => {
        // On Error
        console.error('[GrpcManager] Stream error:', err);
        this.stream = null;
      }
    );
  }

  startHeartbeatLoop() {
    // Clear existing loop
    if (this.heartbeatInterval) clearInterval(this.heartbeatInterval);

    const checkHeartbeat = () => {
      if (!this.client) return;

      const request = { timestamp_ms: Date.now() };

      this.client.Heartbeat(request, (error, response) => {
        if (error) {
          console.error('[GrpcManager] Heartbeat failed:', error.message);
          this.isConnected = false;
          // Trigger reconnection logic via main process listeners if needed
        } else {
          if (!this.isConnected) {
            console.log('[GrpcManager] Connected to backend! Latency:', Date.now() - response.server_timestamp_ms, 'ms');
            this.isConnected = true;
          }
        }
      });
    };

    // Check immediately then every 5s
    checkHeartbeat();
    this.heartbeatInterval = setInterval(checkHeartbeat, 5000);
  }

  confirmIdentity(summonerName, token) {
    return new Promise((resolve, reject) => {
      if (!this.client) return reject(new Error("Client not initialized"));

      const request = { summoner_name: summonerName, token: token };
      this.client.ConfirmIdentity(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  openStream(summonerName, customSessionId, onData, onEnd, onError) {
    if (!this.client) {
      onError(new Error("Client not initialized"));
      return;
    }

    console.log(`[GrpcManager] Opening event stream for ${summonerName}...`);
    const request = { summoner_name: summonerName, custom_session_id: customSessionId };

    this.stream = this.client.OpenEventStream(request);

    this.stream.on('data', (event) => {
      console.log('[GrpcManager] Received event:', event.event_type);
      if (onData) onData(event);
    });

    this.stream.on('end', () => {
      console.log('[GrpcManager] Stream ended');
      if (onEnd) onEnd();
    });

    this.stream.on('error', (e) => {
      console.error('[GrpcManager] Stream error:', e);
      if (onError) onError(e);
    });

    return this.stream;
  }

  joinQueue(summonerName, primaryLane, secondaryLane, region = 'br1') {
    return new Promise((resolve, reject) => {
      if (!this.queueClient) return reject(new Error("Queue Client not initialized"));

      const request = {
        summoner_name: summonerName,
        primary_lane: primaryLane,
        secondary_lane: secondaryLane,
        region: region
      };

      this.queueClient.JoinQueue(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  leaveQueue(summonerName) {
    return new Promise((resolve, reject) => {
      if (!this.queueClient) return reject(new Error("Queue Client not initialized"));

      const request = {
        summoner_name: summonerName
      };

      this.queueClient.LeaveQueue(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  acceptMatch(matchId, summonerName) {
    return new Promise((resolve, reject) => {
      if (!this.matchClient) return reject(new Error("Match Client not initialized"));

      const request = {
        match_id: matchId,
        summoner_name: summonerName
      };

      this.matchClient.AcceptMatch(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  declineMatch(matchId, summonerName) {
    return new Promise((resolve, reject) => {
      if (!this.matchClient) return reject(new Error("Match Client not initialized"));

      const request = {
        match_id: matchId,
        summoner_name: summonerName
      };

      this.matchClient.DeclineMatch(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  cancelMatch(matchId, summonerName, reason) {
    return new Promise((resolve, reject) => {
      if (!this.matchClient) return reject(new Error("Match Client not initialized"));

      const request = {
        match_id: matchId,
        summoner_name: summonerName,
        reason: reason
      };

      this.matchClient.CancelMatch(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  voteGameId(matchId, summonerName, gameId) {
    return new Promise((resolve, reject) => {
      if (!this.matchClient) return reject(new Error("Match Client not initialized"));

      const request = {
        match_id: matchId,
        summoner_name: summonerName,
        game_id: gameId
      };

      this.matchClient.VoteGameId(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === Draft Service Methods ===

  pickChampion(summonerName, matchId, championId) {
    return new Promise((resolve, reject) => {
      if (!this.draftClient) return reject(new Error("Draft Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId,
        champion_id: championId
      };

      this.draftClient.PickChampion(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  banChampion(summonerName, matchId, championId) {
    return new Promise((resolve, reject) => {
      if (!this.draftClient) return reject(new Error("Draft Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId,
        champion_id: championId
      };

      this.draftClient.BanChampion(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  selectLane(summonerName, matchId, lane) {
    return new Promise((resolve, reject) => {
      if (!this.draftClient) return reject(new Error("Draft Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId,
        lane: lane
      };

      this.draftClient.SelectLane(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  confirmDraft(summonerName, matchId) {
    return new Promise((resolve, reject) => {
      if (!this.draftClient) return reject(new Error("Draft Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId
      };

      this.draftClient.ConfirmDraft(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === Game Service Methods ===

  voteWinner(summonerName, matchId, winner) {
    return new Promise((resolve, reject) => {
      if (!this.gameClient) return reject(new Error("Game Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId,
        winner: winner // "blue" ou "red"
      };

      this.gameClient.VoteWinner(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  reportResult(summonerName, matchId, winner) {
    return new Promise((resolve, reject) => {
      if (!this.gameClient) return reject(new Error("Game Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId,
        winner: winner // "blue" ou "red"
      };

      this.gameClient.ReportResult(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  surrender(summonerName, matchId) {
    return new Promise((resolve, reject) => {
      if (!this.gameClient) return reject(new Error("Game Client not initialized"));

      const request = {
        summoner_name: summonerName,
        match_id: matchId
      };

      this.gameClient.Surrender(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === Discord Service Methods ===

  getDiscordStatus() {
    return new Promise((resolve, reject) => {
      if (!this.discordClient) return reject(new Error("Discord Client not initialized"));

      const request = {};

      this.discordClient.GetStatus(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  getDiscordOnlineUsers() {
    return new Promise((resolve, reject) => {
      if (!this.discordClient) return reject(new Error("Discord Client not initialized"));

      const request = {};

      this.discordClient.GetOnlineUsers(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  moveDiscordToTeams(matchId) {
    return new Promise((resolve, reject) => {
      if (!this.discordClient) return reject(new Error("Discord Client not initialized"));

      const request = {
        match_id: matchId
      };

      this.discordClient.MoveToTeams(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  moveDiscordToLobby(matchId) {
    return new Promise((resolve, reject) => {
      if (!this.discordClient) return reject(new Error("Discord Client not initialized"));

      const request = {
        match_id: matchId
      };

      this.discordClient.MoveToLobby(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  getDiscordVoiceChannels() {
    return new Promise((resolve, reject) => {
      if (!this.discordClient) return reject(new Error("Discord Client not initialized"));

      const request = {};

      this.discordClient.GetVoiceChannels(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === LCU Proxy Service Methods ===

  sendLcuResponse(method, endpoint, bodyJson) {
    return new Promise((resolve, reject) => {
      if (!this.lcuClient) return reject(new Error("LCU Client not initialized"));

      // O proto LcuRequest tem: method, endpoint, body_json
      // Mas na prática, quando o Electron recebe lcu_request do stream,
      // ele executa e responde. O método Request pode ser usado para enviar
      // requisições LCU do Electron para o backend processar.
      // Por enquanto, deixamos vazio pois o fluxo atual é via eventos no stream.
      const request = {
        method: method || "GET",
        endpoint: endpoint || "",
        body_json: bodyJson ? JSON.stringify(bodyJson) : ""
      };

      this.lcuClient.Request(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === Session Service Additional Methods ===

  getActiveSessions() {
    return new Promise((resolve, reject) => {
      if (!this.client) return reject(new Error("Session Client not initialized"));

      const request = {};

      this.client.GetActiveSessions(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }
}

module.exports = new GrpcManager();
