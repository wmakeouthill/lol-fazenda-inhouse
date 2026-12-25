const grpc = require('@grpc/grpc-js');
const protoLoader = require('@grpc/proto-loader');
const path = require('path');
const { app } = require('electron');

// sem teto, a espera entre tentativas do grpc-js cresce até 120 s: servidor de volta, app parado
const CHANNEL_OPTIONS = { 'grpc.max_reconnect_backoff_ms': 3000 };

class GrpcManager {
  constructor() {
    this.client = null;
    this.stream = null;
    this.isConnected = false;
    this.reconnectTimer = null;
    this.heartbeatInterval = null;
    this.backendUrl = 'localhost:50052'; // Default gRPC port
    this.streamState = null;
    this.streamReconnectTimer = null;
    this.isRestoringStream = false;
    this.streamReconnectDelayMs = 1500;
    this.onConnectionChange = null;
    this.hasEverConnected = false;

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

    if (this.stream) {
      try {
        this.stream.cancel();
      } catch (_error) {}
      this.stream = null;
    }

    console.log(`[GrpcManager] Connecting to gRPC server at ${this.backendUrl}...`);

    const SessionService = this.protoDescriptor.lol_fazenda.gateway.v1.SessionService;
    this.client = new SessionService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );


    const QueueService = this.protoDescriptor.lol_fazenda.gateway.v1.QueueService;
    this.queueClient = new QueueService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    const MatchService = this.protoDescriptor.lol_fazenda.gateway.v1.MatchService;
    this.matchClient = new MatchService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    const DraftService = this.protoDescriptor.lol_fazenda.gateway.v1.DraftService;
    this.draftClient = new DraftService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    const GameService = this.protoDescriptor.lol_fazenda.gateway.v1.GameService;
    this.gameClient = new GameService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    const DiscordService = this.protoDescriptor.lol_fazenda.gateway.v1.DiscordService;
    this.discordClient = new DiscordService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    const LcuProxyService = this.protoDescriptor.lol_fazenda.gateway.v1.LcuProxyService;
    this.lcuClient = new LcuProxyService(
      this.backendUrl,
      grpc.credentials.createInsecure(),
      CHANNEL_OPTIONS
    );

    // Initial heartbeat to verify connection
    this.startHeartbeatLoop();
  }

  startStream(summonerName, customSessionId, onData) {
    if (!customSessionId) {
      console.error('[GrpcManager] Cannot start stream: customSessionId required');
      return;
    }

    this.streamState = {
      summonerName,
      customSessionId,
      onData,
    };

    if (!this.client || !this.isConnected) {
      console.warn('[GrpcManager] Cannot start stream: Client not connected');
      this.scheduleStreamReconnect('start-stream-before-connection');
      return;
    }

    if (this.stream) {
      console.log('[GrpcManager] Stream already open, closing...');
      try {
        this.stream.cancel();
      } catch (_error) {}
      this.stream = null;
    }

    void this.restoreStream('manual-start');
  }

  /** Este app deixa de ouvir pela conta atual, sem tentar de novo. */
  stopStream() {
    this.clearStreamReconnectTimer();
    this.streamState = null;
    if (this.stream) {
      try {
        this.stream.cancel();
      } catch (_error) {}
      this.stream = null;
    }
  }

  buildSessionMetadata(customSessionId = null, required = false) {
    const metadata = new grpc.Metadata();
    const sessionId = customSessionId || this.streamState?.customSessionId;

    if (!sessionId) {
      if (required) throw new Error('customSessionId required');
      return metadata;
    }

    metadata.add('x-custom-session-id', String(sessionId));
    return metadata;
  }

  startHeartbeatLoop() {
    // Clear existing loop
    if (this.heartbeatInterval) clearInterval(this.heartbeatInterval);

    const checkHeartbeat = () => {
      if (!this.client) return;

      const request = { timestamp_ms: Date.now() };

      // sem prazo, uma conexão morta deixaria o sinal de vida esperando para sempre
      this.client.Heartbeat(request, { deadline: Date.now() + 4000 }, (error, response) => {
        if (error) {
          console.error('[GrpcManager] Heartbeat failed:', error.message);
          const wasConnected = this.isConnected;
          this.isConnected = false;
          // o canal pode parecer aberto e não entregar mais nada (PC dormiu): abre outro na volta
          if (this.stream) {
            const dead = this.stream;
            this.stream = null;
            dead.cancel();
          }
          if (wasConnected && this.onConnectionChange) {
            this.onConnectionChange({ connected: false, reason: 'heartbeat_failed' });
          }
          this.checkWhenReady(checkHeartbeat);
        } else {
          if (!this.isConnected) {
            console.log('[GrpcManager] Connected to backend! Latency:', Date.now() - response.server_timestamp_ms, 'ms');
            this.isConnected = true;
            const isReconnected = this.hasEverConnected;
            this.hasEverConnected = true;
            if (this.onConnectionChange) {
              this.onConnectionChange({
                connected: true,
                reconnected: isReconnected,
                reason: isReconnected ? 'heartbeat_restored' : 'heartbeat_connected',
              });
            }
            if (this.streamState && !this.stream) {
              void this.restoreStream('heartbeat-restored');
            }
          }
        }
      });
    };

    // Check immediately then every 5s
    checkHeartbeat();
    this.heartbeatInterval = setInterval(checkHeartbeat, 5000);
  }

  /** Canal caído: confere assim que ele voltar, sem esperar a próxima batida de 5 s. */
  checkWhenReady(check) {
    const client = this.client;
    // canal pronto e batida falhando é outro problema: esperar por ele viraria um laço
    const ready = client.getChannel().getConnectivityState(false) === grpc.connectivityState.READY;
    if (ready || this.waitingReady === client) return;
    this.waitingReady = client;
    client.waitForReady(Date.now() + 60000, (error) => {
      this.waitingReady = null;
      if (!error && this.client === client) check();
    });
  }

  confirmIdentity(summonerName, token) {
    return new Promise((resolve, reject) => {
      if (!this.client) return reject(new Error("Sem conexão com o servidor. Tente de novo."));
      if (!token) return reject(new Error("customSessionId required"));

      const request = { summoner_name: summonerName, token: token };
      this.client.ConfirmIdentity(request, this.buildSessionMetadata(token, true), (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  openStream(summonerName, customSessionId, onData, onEnd, onError) {
    if (!this.client) {
      onError(new Error("Sem conexão com o servidor. Tente de novo."));
      return;
    }

    if (!customSessionId) {
      onError(new Error("customSessionId required"));
      return;
    }

    console.log(`[GrpcManager] Opening event stream for ${summonerName}...`);
    const request = { summoner_name: summonerName, custom_session_id: customSessionId };

    this.stream = this.client.OpenEventStream(request, this.buildSessionMetadata(customSessionId, true));
    const activeStream = this.stream;

    activeStream.on('data', (event) => {
      console.log('[GrpcManager] Received event:', event.event_type);
      if (onData) onData(event);
    });

    activeStream.on('end', () => {
      console.log('[GrpcManager] Stream ended');
      if (this.stream === activeStream) {
        this.stream = null;
        this.scheduleStreamReconnect('stream-ended');
      }
      if (onEnd) onEnd();
    });

    activeStream.on('error', (e) => {
      console.error('[GrpcManager] Stream error:', e);
      if (this.stream === activeStream) {
        this.stream = null;
        // 7: o servidor encerrou o canal porque a conta abriu em outro PC (E284); insiste devagar
        const tomada = e.code === 7;
        if (tomada) this.onIdentity?.(summonerName, customSessionId, e);
        this.scheduleStreamReconnect('stream-error', tomada ? 30000 : undefined);
      }
      if (onError) onError(e);
    });

    return activeStream;
  }

  clearStreamReconnectTimer() {
    if (this.streamReconnectTimer) {
      clearTimeout(this.streamReconnectTimer);
      this.streamReconnectTimer = null;
    }
  }

  scheduleStreamReconnect(reason, delayMs = this.streamReconnectDelayMs) {
    if (!this.streamState || this.streamReconnectTimer || this.stream) {
      return;
    }

    console.log(`[GrpcManager] Scheduling stream reconnect (${reason}) in ${delayMs}ms`);
    this.streamReconnectTimer = setTimeout(() => {
      this.streamReconnectTimer = null;
      void this.restoreStream(reason);
    }, delayMs);
  }

  async restoreStream(reason = 'restore') {
    if (!this.streamState || this.isRestoringStream) {
      return;
    }

    // o motivo do registro é a origem mais o último tropeço, sem acumular (E166)
    const origin = String(reason).split('/')[0];

    if (!this.client || !this.isConnected) {
      this.scheduleStreamReconnect(`${origin}/waiting-connection`);
      return;
    }

    this.isRestoringStream = true;
    this.clearStreamReconnectTimer();

    const { summonerName, customSessionId, onData } = this.streamState;
    if (!customSessionId) {
      console.error('[GrpcManager] Cannot restore stream: customSessionId required');
      this.isRestoringStream = false;
      return;
    }

    let failure = null;
    try {
      await this.confirmIdentity(summonerName, customSessionId);
    } catch (error) {
      console.error('[GrpcManager] Failed to confirm identity before restoring stream:', error);
      failure = error;
    }

    // parado ou trocado enquanto confirmava: a resposta é de um canal que já não existe (E265)
    if (this.streamState?.customSessionId !== customSessionId) {
      this.isRestoringStream = false;
      this.scheduleStreamReconnect(`${origin}/session-changed`);
      return;
    }

    this.onIdentity?.(summonerName, customSessionId, failure);
    if (failure) {
      this.isRestoringStream = false;
      // conta aberta em outro PC: insiste devagar
      this.scheduleStreamReconnect(`${origin}/confirm-identity-failed`, failure.code === 7 ? 30000 : undefined);
      return;
    }

    try {
      if (this.stream) {
        try {
          this.stream.cancel();
        } catch (_error) {}
        this.stream = null;
      }

      this.openStream(
        summonerName,
        customSessionId,
        (event) => {
          if (onData) onData(event);
        },
        () => {
          console.log('[GrpcManager] Stream ended by server');
        },
        (err) => {
          console.error('[GrpcManager] Stream error:', err);
        }
      );
    } catch (error) {
      console.error('[GrpcManager] Failed to restore stream:', error);
      this.scheduleStreamReconnect(`${origin}/open-stream-failed`);
    } finally {
      this.isRestoringStream = false;
    }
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

      this.queueClient.JoinQueue(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.queueClient.LeaveQueue(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.matchClient.AcceptMatch(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.matchClient.DeclineMatch(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.matchClient.CancelMatch(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.matchClient.VoteGameId(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.draftClient.PickChampion(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.draftClient.BanChampion(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.draftClient.ConfirmDraft(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.gameClient.VoteWinner(request, this.buildSessionMetadata(null, true), (error, response) => {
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

      this.gameClient.ReportResult(request, this.buildSessionMetadata(null, true), (error, response) => {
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

  /**
   * Envia a resposta de uma requisição LCU (solicitada via evento lcu_request no stream).
   * requestId = id do evento; statusCode/bodyJson/errorMessage = resultado da execução local.
   */
  sendLcuResponseToBackend(requestId, statusCode, bodyJson, errorMessage) {
    return new Promise((resolve, reject) => {
      if (!this.lcuClient) return reject(new Error("LCU Client not initialized"));
      const request = {
        request_id: String(requestId || ""),
        status_code: Number(statusCode) || 200,
        body_json: typeof bodyJson === "string" ? bodyJson : JSON.stringify(bodyJson || {}),
        error_message: String(errorMessage || "")
      };
      this.lcuClient.SendLcuResponse(request, (error, response) => {
        if (error) return reject(error);
        resolve(response);
      });
    });
  }

  // === Session Service Additional Methods ===

}

module.exports = new GrpcManager();
