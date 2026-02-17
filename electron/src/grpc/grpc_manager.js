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

    // Protos path
    // Em produção, os recursos podem estar em lugares diferentes, mas por enquanto assumimos desenvolvimento
    this.protoPath = path.join(__dirname, '..', '..', 'protos', 'lol_fazenda', 'gateway', 'v1', 'session.proto');
    this.definitions = null;
    this.protoDescriptor = null;
  }

  init(backendUrl) {
    if (backendUrl) {
      // Remove protocol if present (grpc://)
      this.backendUrl = backendUrl.replace(/^grpc:\/\//, '');
    }

    console.log(`[GrpcManager] Initializing with proto path: ${this.protoPath}`);

    try {
      this.definitions = protoLoader.loadSync(this.protoPath, {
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
      console.log('[GrpcManager] Proto loaded successfully');

      this.connect();
    } catch (error) {
      console.error('[GrpcManager] Failed to load proto:', error);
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
}

module.exports = new GrpcManager();
