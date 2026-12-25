import { fullName, headerName, sameName } from '../../utils/names';
import { Component, OnInit, OnDestroy, ChangeDetectionStrategy, ChangeDetectorRef, NgZone, signal, computed, effect, input, output, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subject, Observable } from 'rxjs';
import { takeUntil } from 'rxjs/operators';
import { Player, QueueStatus, QueuePreferences } from '../../interfaces';
import { DiscordIntegrationService } from '../../services/discord-integration.service';
import { LaneSelectorComponent } from '../lane-selector/lane-selector';
import { ApiService } from '../../services/api';
import { ProfileIconService } from '../../services/profile-icon.service';
import { ConfirmService } from '../confirm-dialog/confirm-dialog';

@Component({
  selector: 'app-queue',
  standalone: true,
  imports: [CommonModule, FormsModule, LaneSelectorComponent],
  templateUrl: './queue.html',
  styleUrl: './queue.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class QueueComponent implements OnInit, OnDestroy {
  // =============================================================================
  // DEPENDENCY INJECTION (inject())
  // =============================================================================
  public readonly discordService = inject(DiscordIntegrationService);
  private readonly apiService = inject(ApiService);
  private readonly profileIconService = inject(ProfileIconService);
  private readonly confirmation = inject(ConfirmService);
  private readonly cdr = inject(ChangeDetectorRef);
  private readonly ngZone = inject(NgZone);

  // =============================================================================
  // INPUTS & OUTPUTS (input() & output())
  // =============================================================================
  isInQueue = input<boolean>(false);
  /** O servidor ainda não disse se este jogador está na fila: não afirmar que está fora. */
  checkingQueue = input<boolean>(false);
  accountRefused = input<boolean>(false); // a conta está aberta em outro PC (E304)
  queueStatus = input<QueueStatus>({
    playersInQueue: 0,
    averageWaitTime: 0,
    estimatedMatchTime: 0,
    isActive: true
  });
  currentPlayer = input<Player | null>(null);
  inDraftPhase = input<boolean>(false); // ✅ Evita loops de reload quando em draft
  inGamePhase = input<boolean>(false);  // ✅ Evita loops de reload quando em game

  joinQueue = output<QueuePreferences>();
  leaveQueue = output<void>();
  joinDiscordQueueWithFullData = output<{ player: Player | null, preferences: QueuePreferences }>();
  refreshData = output<void>();
  autoRefreshToggle = output<boolean>();

  // =============================================================================
  // COMPONENT STATE (signal())
  // Lane selector
  showLaneSelector = signal<boolean>(false);
  queuePreferences = signal<QueuePreferences>({
    primaryLane: '',
    secondaryLane: ''
  });

  // Discord Integration (dados vindos do backend)
  isDiscordConnected = signal<boolean>(false);
  noBot = computed(() => this.discordService.noBot());
  /** Sem bot no servidor, a fila não espera pelo Discord (E499). */
  private readonly discordAllows = computed(() => this.isDiscordConnected() || this.noBot());
  discordUsersOnline = signal<any[]>([]);
  /** O Discord aberto neste PC: só a linha dele pode ser vinculada (E234). */
  localDiscord = signal<{ id: string; username: string } | null>(null);
  /** Quem está agora no canal de voz; a lista traz também os vinculados que saíram (E238). */
  inChannelCount = computed(() => this.discordUsersOnline().filter(user => user.inChannel !== false).length);

  // ✅ Indicador de dados stale
  isDataStale = signal<boolean>(false);

  // UI state
  activeTab = signal<'queue' | 'lobby' | 'all'>('all');
  isRefreshing = signal<boolean>(false);

  // Cleanup
  private readonly destroy$ = new Subject<void>();
  private lobbyInterval?: ReturnType<typeof setInterval>;

  // ✅ Timer para atualizar tempos dos jogadores na fila
  private playersTimeInterval?: number;

  // ✅ Scheduler para verificar partida ativa (reconexão/redirecionamento)
  private activeMatchCheckInterval?: number;
  private readonly ACTIVE_MATCH_CHECK_INTERVAL_MS = 5000; // 5 segundos

  // =============================================================================
  // COMPUTED SIGNALS (valores derivados)
  // =============================================================================
  canJoinDiscordQueueComputed = computed(() => {
    const inQueue = this.isInQueue();
    const player = this.currentPlayer();
    const connected = this.discordAllows();
    const status = this.queueStatus();

    if (inQueue) return false;
    if (!player?.displayName) return false;
    if (!connected) return false;
    if (!status.isActive) return false;

    return true;
  });

  estimatedTimeText = computed(() => {
    const status = this.queueStatus();
    if (!status.estimatedMatchTime) return 'Calculando...';

    const minutes = Math.floor(status.estimatedMatchTime / 60);
    const seconds = status.estimatedMatchTime % 60;

    return minutes > 0 ? `~${minutes}m ${seconds}s` : `~${seconds}s`;
  });

  queueHealthColor = computed(() => {
    const status = this.queueStatus();
    if (!status.isActive) return '#ff4444';
    if (status.playersInQueue >= 10) return '#44ff44';
    if (status.playersInQueue >= 5) return '#ffaa44';
    return '#ff8844';
  });

  playerRankDisplay = computed(() => {
    const player = this.currentPlayer();
    return player?.customLp ? `${player.customLp} LP` : '0 LP';
  });

  playerTag = computed(() => {
    const player = this.currentPlayer();
    return player?.tagLine || '';
  });

  // =============================================================================
  // CONSTRUCTOR & EFFECTS
  // =============================================================================
  constructor() {
    // Effect 1: Reagir a mudanças em currentPlayer
    effect(() => {
      const newPlayer = this.currentPlayer();
      if (newPlayer) {
        console.log('🔄 [Queue] CurrentPlayer atualizado via effect');
        this.handleCurrentPlayerChange(newPlayer);
      }
    });

    // recarregado ou de volta à fila: as rotas vêm da vaga que o servidor diz ser a sua
    effect(() => {
      const mine: any = this.queueStatus()?.playersInQueueList?.find((p: any) => p.isCurrentPlayer);
      if (mine?.primaryLane) {
        this.queuePreferences.set({ primaryLane: mine.primaryLane, secondaryLane: mine.secondaryLane });
      }
    });

    // Effect 4: Parar verificação de active match se entrar em draft/game
    effect(() => {
      const inDraft = this.inDraftPhase();
      const inGame = this.inGamePhase();

      if (inDraft || inGame) {
        console.log('🛑 [Queue] Jogador entrou em draft/game, parando active match check');
        this.stopActiveMatchCheck();
      }
    });

    // Effect 5: Atualizar dados stale do Discord periodicamente
    effect(() => {
      const connected = this.isDiscordConnected();
      if (connected) {
        // Setup já está em setupDiscordListeners
      }
    });
  }

  // =============================================================================
  // LIFECYCLE METHODS
  // =============================================================================
  ngOnInit(): void {
    console.log('🎯 [Queue] Componente inicializado');

    // ✅ Verificar e conectar WebSocket se necessário
    if (!this.apiService.isWebSocketConnected()) {
      console.log('🔄 [Queue] WebSocket não conectado, forçando conexão...');
      this.apiService.connect().subscribe();
    }

    this.setupDiscordListeners();
    void this.findLocalDiscord();
    // ✅ Iniciar timer para atualizar tempos dos jogadores na fila
    this.startPlayersTimeUpdate();

    // ✅ Iniciar verificação de partida ativa (reconexão automática)
    this.startActiveMatchCheck();
  }

  ngOnDestroy(): void {
    console.log('🛑 [Queue] Componente destruído');

    this.destroy$.next();
    this.destroy$.complete();
    this.cleanup();

    // ✅ Parar verificação de partida ativa
    this.stopActiveMatchCheck();
    clearInterval(this.lobbyInterval);

    console.log('✅ [Queue] Cleanup completo');
  }

  // =============================================================================
  // PRIVATE HANDLERS FOR EFFECTS
  // =============================================================================
  private handleCurrentPlayerChange(newPlayer: Player): void {
    console.log('🔄 [Queue] CurrentPlayer atualizado');
    // Enviar dados LCU para Discord (backend gerencia a vinculação)
    if (newPlayer?.displayName) {
      console.log('🎮 [Queue] Enviando dados do LCU para identificação Discord...');
      this.discordService.sendLCUData({
        displayName: newPlayer.displayName
      });
    }
  }

  private cleanup(): void {
    // ✅ stopAutoRefresh() removido - WebSocket push em tempo real não precisa de polling
    this.stopPlayersTimeUpdate();
    this.stopActiveMatchCheck(); // ✅ NOVO: Parar verificação de partida ativa
  }

  private setupDiscordListeners(): void {
    console.log('🔗 [Queue] Configurando listeners Discord...');

    this.discordService.onConnectionChange().pipe(
      takeUntil(this.destroy$)
    ).subscribe(connected => {
      const currentConnected = this.isDiscordConnected();
      if (currentConnected !== connected) {
        this.isDiscordConnected.set(connected);
        console.log(`🔗 [Queue] Discord connection: ${connected}`);
      }
    });

    this.discordService.onUsersUpdate().pipe(
      takeUntil(this.destroy$)
    ).subscribe(users => {
      // ✅ CRÍTICO: SEMPRE criar nova referência para forçar detecção de mudanças
      // Signals comparam por REFERÊNCIA, não por conteúdo!
      const newUsers = [...users];

      // Atualizar sempre que houver qualquer mudança: length, IDs ou conteúdo dos vínculos
      const currentUsers = this.discordUsersOnline();
      const hasChanged =
        currentUsers.length !== newUsers.length ||
        newUsers.some((u: any, i: number) => {
          const cur = currentUsers[i];
          if (!cur || cur.id !== u.id) return true;
          // Detecta mudança em linkedNickname (ex: vínculo recém-criado)
          const curLinked = cur.linkedNickname ? JSON.stringify(cur.linkedNickname) : null;
          const newLinked = u.linkedNickname ? JSON.stringify(u.linkedNickname) : null;
          return curLinked !== newLinked || cur.hasAppOpen !== u.hasAppOpen || cur.inChannel !== u.inChannel;
        });

      if (hasChanged) {
        this.discordUsersOnline.set(newUsers);
      }
      // o Discord pode ter sido aberto ou trocado depois do app; o pipe dele recusa excesso
      if (Date.now() - this.discordReadAt >= 30_000) void this.findLocalDiscord();
    });

    // ✅ Verificar dados stale periodicamente
    this.lobbyInterval = setInterval(() => {
      // quem entrou ou saiu do canal de voz; o servidor guarda a resposta por 5 s (E238)
      this.discordService.requestDiscordUsers();
      this.isDataStale.set(this.discordService.isDataStaleIndicator());

      // ✅ CRÍTICO: Criar nova referência ao obter dados com fallback
      const usersWithFallback = this.discordService.getUsersWithFallback();
      this.discordUsersOnline.set([...usersWithFallback]);
    }, 5000); // Verificar a cada 5 segundos

    this.discordService.checkConnection();
  }


  // Método chamado pelo template (compatibilidade)
  refreshPlayersData(): void {
    console.log('🔄 [Queue] refreshPlayersData chamado - forçando atualização completa');
    console.log('🔄 [Queue] Estado atual:', {
      isInQueue: this.isInQueue(),
      currentPlayer: this.currentPlayer()?.displayName,
      playersInQueue: this.queueStatus()?.playersInQueue
    });

    if (this.isRefreshing()) {
      console.log('⚠️ [Queue] Refresh já em andamento, ignorando...');
      return;
    }

    this.isRefreshing.set(true);
    console.log('🔄 [Queue] Iniciando refresh completo...');

    // ✅ NOVO: Sincronizar cache do backend com o banco
    this.apiService.refreshQueueCache().subscribe({
      next: (response: any) => {
        console.log('✅ [Queue] Cache do backend sincronizado:', response);
      },
      error: (err: any) => {
        console.error('❌ [Queue] Erro ao sincronizar cache:', err);
      }
    });

    // ✅ NOVO: Feedback visual imediato
    console.log('🔄 [Queue] Solicitando atualização completa do estado da fila e Discord ao componente pai...');
    this.refreshData.emit();

    // ✅ NOVO: Notificação visual para o usuário
    console.log('🔄 [Queue] Atualizando dados da fila e Discord...');

    // ✅ NOVO: Forçar detecção de mudanças imediatamente
    this.cdr.detectChanges();

    // Parar o indicador de loading após 3 segundos (tempo suficiente para backend responder)
    setTimeout(() => {
      this.isRefreshing.set(false);
      this.cdr.detectChanges();
      console.log('✅ [Queue] Refresh completo finalizado');
    }, 3000);
  }

  /** Tempo na fila, tirado da hora de entrada: nada para ligar ou desligar (E140). */
  getTimerDisplay(): string {
    const mine: any = this.queueStatus()?.playersInQueueList?.find((p: any) => this.isCurrentPlayer(p));
    const timer = mine?.joinTime ? this.calculateTimeInQueue(mine.joinTime).seconds : 0;
    const minutes = Math.floor(timer / 60);
    const seconds = timer % 60;
    return `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;
  }

  // =============================================================================
  // QUEUE ACTIONS (backend gerencia a lógica da fila)
  // =============================================================================
  onJoinQueue(): void {
    const queueStatusValue = this.queueStatus();
    if (!queueStatusValue.isActive) return;
    // o botão diz o motivo antes de pedir rota (E264)
    if (this.apiService.isRefusedAccount(this.currentPlayer()?.displayName ?? '')) {
      void this.confirmation.tell('Esta conta já está aberta em outro computador.');
      return;
    }
    console.log('🎮 [Queue] Abrindo seletor de lanes...');
    console.log('🎮 [Queue] Estado antes de abrir modal:', {
      showLaneSelector: this.showLaneSelector(),
      isVisible: this.showLaneSelector()
    });
    this.showLaneSelector.set(true);
    console.log('🎮 [Queue] Modal definido como visível:', this.showLaneSelector());
    this.cdr.detectChanges(); // ✅ Forçar detecção de mudanças
  }

  // Métodos Discord chamados pelo template
  onJoinDiscordQueue(): void {
    console.log('🔍 [Queue] Entrada Discord solicitada');
    console.log('🔍 [Queue] Estado atual antes da entrada:', {
      isInQueue: this.isInQueue(),
      currentPlayer: this.currentPlayer()?.displayName,
      isDiscordConnected: this.isDiscordConnected(),
      canJoinQueue: this.canJoinDiscordQueue()
    });

    if (!this.canJoinDiscordQueue()) {
      console.warn('⚠️ [Queue] Não é possível entrar na fila - condições não atendidas');
      return;
    }

    console.log('🎮 [Queue] Todas as condições atendidas - abrindo seletor de lanes...');
    this.onJoinQueue();
  }

  /**
   * Verifica se o jogador pode entrar na fila Discord
   * Condições: LCU conectado + Discord bot ativo + Jogador no canal monitorado
   * ✅ CORRIGIDO: Método agora apenas verifica condições, não executa ações
   */
  canJoinDiscordQueue(): boolean {
    // Verificar se não está já na fila
    if (this.isInQueue() || this.accountRefused()) {
      return false;
    }

    // Verificar se tem jogador atual
    const currentPlayerValue = this.currentPlayer();
    if (!currentPlayerValue?.displayName) {
      return false;
    }

    // Verificar se Discord está conectado, quando o servidor tem bot
    if (!this.discordAllows()) {
      return false;
    }

    // Verificar se sistema está ativo
    const queueStatusValue = this.queueStatus();
    if (!queueStatusValue.isActive) {
      return false;
    }

    // Adicionar verificação de canal monitorado quando implementado
    // Por enquanto, retorna true se todas as outras condições forem atendidas
    return true;
  }

  onLeaveDiscordQueue(): void {
    console.log('🔍 [Queue] Saída Discord solicitada');
    const currentPlayerValue = this.currentPlayer();
    console.log('🔍 [Queue] Estado atual antes da saída:', {
      isInQueue: this.isInQueue(),
      currentPlayer: currentPlayerValue?.displayName,
      isDiscordConnected: this.isDiscordConnected()
    });

    if (!currentPlayerValue?.displayName) {
      console.error('❌ [Queue] Dados do jogador não disponíveis para sair da fila');
      return;
    }

    console.log('✅ [Queue] Delegando saída da fila para o componente pai');
    this.onLeaveQueue();
  }

  onConfirmDiscordQueue(preferences: QueuePreferences): void {
    console.log('✅ [Queue] Confirmação Discord recebida');
    this.onConfirmJoinQueue(preferences);
  }

  onConfirmJoinQueue(preferences: QueuePreferences): void {
    console.log('✅ [Queue] Confirmando entrada na fila');
    const currentPlayerValue = this.currentPlayer();
    console.log('✅ [Queue] Estado atual na confirmação:', {
      isInQueue: this.isInQueue(),
      currentPlayer: currentPlayerValue?.displayName,
      preferences: preferences
    });

    this.queuePreferences.set(preferences);
    this.showLaneSelector.set(false);

    // Validações básicas (backend fará validações completas)
    if (!currentPlayerValue?.displayName) {
      void this.confirmation.tell('Erro: Dados do Riot ID não disponíveis. Certifique-se de que o League of Legends está aberto.');
      return;
    }

    if (!this.discordAllows()) {
      void this.confirmation.tell('Erro: Discord não conectado. Verifique a conexão.');
      return;
    }

    // Usar o novo sistema de fila centralizado
    console.log('✅ [Queue] Entrando na fila via novo sistema centralizado');
    this.joinQueue.emit(preferences);

    console.log('✅ [Queue] Emissão de entrada na fila concluída');
  }

  onCloseLaneSelector(): void {
    this.showLaneSelector.set(false);
    this.cdr.detectChanges(); // ✅ Forçar detecção de mudanças
  }

  onLeaveQueue(): void {
    console.log('🔍 [Queue] Saindo da fila');
    this.leaveQueue.emit();
  }

  // =============================================================================
  // DISPLAY UTILITIES (funções puras para UI)
  // =============================================================================
  getEstimatedTimeText(): string {
    const queueStatusValue = this.queueStatus();
    if (!queueStatusValue.estimatedMatchTime) return 'Calculando...';

    const minutes = Math.floor(queueStatusValue.estimatedMatchTime / 60);
    const seconds = queueStatusValue.estimatedMatchTime % 60;

    return minutes > 0 ? `~${minutes}m ${seconds}s` : `~${seconds}s`;
  }

  getQueueHealthColor(): string {
    const queueStatusValue = this.queueStatus();
    if (!queueStatusValue.isActive) return '#ff4444';
    if (queueStatusValue.playersInQueue >= 10) return '#44ff44';
    if (queueStatusValue.playersInQueue >= 5) return '#ffaa44';
    return '#ff8844';
  }

  getLaneName(laneId: string): string {
    const lanes: { [key: string]: string } = {
      'top': 'Topo',
      'jungle': 'Selva',
      'mid': 'Meio',
      'bot': 'Atirador',
      'adc': 'Atirador',
      'support': 'Suporte',
      'fill': 'Qualquer'
    };
    return lanes[laneId] || 'Qualquer';
  }

  getLaneIcon(laneId: string): string {
    const icons: { [key: string]: string } = {
      'top': '⚔️',
      'jungle': '🌲',
      'mid': '⭐',
      'bot': '🏹',
      'adc': '🏹',
      'support': '🛡️',
      'fill': '🎲'
    };
    return icons[laneId] || '🎲';
  }

  getPlayerRankDisplay(): string {
    const currentPlayerValue = this.currentPlayer();
    return currentPlayerValue?.customLp ? `${currentPlayerValue.customLp} LP` : '0 LP';
  }

  getPlayerTag(): string {
    const currentPlayerValue = this.currentPlayer();
    return currentPlayerValue?.tagLine || '';
  }

  getProfileIconUrl(player?: any): Observable<string> {
    const currentPlayerValue = this.currentPlayer();
    const identifier = player?.summonerName || currentPlayerValue?.displayName || '';
    // O serviço já lida com o caso de identificador vazio, retornando o ícone padrão.
    return this.profileIconService.getProfileIconUrl(identifier);
  }

  onProfileIconError(event: Event): void {
    const target = event.target as HTMLImageElement;
    if (target) {
      // ✅ CORRIGIDO: Usar o método do ProfileIconService para fallbacks
      const currentPlayerValue = this.currentPlayer();
      const profileIconId = currentPlayerValue?.profileIconId ? Number(currentPlayerValue.profileIconId) : undefined;
      this.profileIconService.onProfileIconError(event, profileIconId);
    }
  }

  onProfileIconLoad(event: Event): void {
    console.log('✅ [Queue] Profile icon carregado com sucesso');
  }

  // =============================================================================
  // TABLE UTILITIES
  // =============================================================================
  setActiveTab(tab: 'queue' | 'lobby' | 'all'): void {
    this.activeTab.set(tab);
    this.cdr.detectChanges();
  }

  trackByPlayerId(index: number, player: any): string {
    return player?.id?.toString() || index.toString();
  }

  trackByDiscordUserId(index: number, user: any): string {
    return user?.id?.toString() || index.toString();
  }

  isCurrentPlayer(player: any): boolean {
    // ✅ PRIORIDADE 1: Usar campo isCurrentPlayer do backend (mais confiável)
    if (player?.isCurrentPlayer === true) {
      return true;
    }

    // ✅ FALLBACK: Comparação manual como backup
    const currentPlayerValue = this.currentPlayer();
    if (!currentPlayerValue?.displayName) {
      return false;
    }

    const currentDisplayName = currentPlayerValue.displayName;
    const playerFullName = player.tagLine ? `${player.summonerName}#${player.tagLine}` : player.summonerName;

    return sameName(playerFullName, currentDisplayName);
  }

  // ✅ NOVO: Método auxiliar para calcular tempo na fila (usado tanto pelo timer quanto pela tabela)
  private calculateTimeInQueue(joinTime: string | Date): { seconds: number, display: string } {
    try {
      const joinTimeDate = typeof joinTime === 'string' ? new Date(joinTime) : joinTime;
      const now = new Date();
      const diffMs = now.getTime() - joinTimeDate.getTime();

      if (diffMs < 0) {
        return { seconds: 0, display: '0s' };
      }

      const diffSeconds = Math.floor(diffMs / 1000);

      return { seconds: diffSeconds, display: this.formatDuration(diffSeconds) };
    } catch (error) {
      console.warn('⚠️ [Queue] Erro ao calcular tempo na fila:', error);
      return { seconds: 0, display: '0s' };
    }
  }

  formatDuration(total: number): string {
    const minutes = Math.floor(total / 60);
    const seconds = Math.floor(total % 60);
    return minutes > 0 ? `${minutes}m ${seconds}s` : `${seconds}s`;
  }

  getTimeInQueue(player: any): string {
    if (!player?.joinTime) {
      return '0s';
    }

    // ✅ CORRIGIDO: Usar método auxiliar para garantir consistência
    return this.calculateTimeInQueue(player.joinTime).display;
  }

  isUserInQueue(user: any): boolean {
    // ✅ CORRIGIDO: Verificar se o usuário Discord vinculado está na fila
    const queueStatusValue = this.queueStatus();
    if (!queueStatusValue?.playersInQueueList || !this.hasLinkedNickname(user)) {
      return false;
    }

    const linkedNickname = this.getLinkedNickname(user);
    if (!linkedNickname) {
      return false;
    }

    // ✅ PRIORIDADE 1: Se o usuário atual é o mesmo que está sendo checado e tem isCurrentPlayer=true
    const currentPlayerValue = this.currentPlayer();
    if (currentPlayerValue?.displayName &&
      sameName(linkedNickname, currentPlayerValue.displayName)) {
      const currentPlayerInQueue = queueStatusValue.playersInQueueList.find((player: any) =>
        player.isCurrentPlayer === true
      );
      if (currentPlayerInQueue) {
        return true;
      }
    }

    // ✅ PRIORIDADE 2: Buscar o usuário na lista da fila usando o linkedNickname
    const playerInQueue = queueStatusValue.playersInQueueList.find((player: any) => {
      const playerFullName = player.tagLine ? `${player.summonerName}#${player.tagLine}` : player.summonerName;

      return sameName(playerFullName, linkedNickname);
    });

    const inQueue = !!playerInQueue;

    // ✅ DEBUG: Log apenas quando muda de estado
    if (user.lastQueueStatus !== inQueue) {
      console.log(`🔍 [Queue] Discord user ${user.username} queue status:`, {
        linkedNickname: linkedNickname,
        inQueue: inQueue,
        playerFound: playerInQueue ? playerInQueue.summonerName : 'none',
        isCurrentPlayer: playerInQueue?.isCurrentPlayer || false
      });
      user.lastQueueStatus = inQueue;
    }

    return inQueue;
  }

  // =============================================================================
  // DISCORD UTILITIES (backend gerencia vinculação)
  // =============================================================================
  hasLinkedNickname(user: any): boolean {
    // Verificar se tem linkedNickname (string ou objeto)
    if (user?.linkedNickname) {
      if (typeof user.linkedNickname === 'string') {
        return true;
      }
      if (typeof user.linkedNickname === 'object' &&
        user.linkedNickname.gameName &&
        user.linkedNickname.tagLine) {
        return true;
      }
    }

    // Verificar novo formato linkedDisplayName
    if (user?.linkedDisplayName && typeof user.linkedDisplayName === 'string') {
      return true;
    }

    return false;
  }

  getLinkedNickname(user: any): string {
    if (!user?.linkedNickname) {
      return '';
    }

    // Se for string (displayName direto), retornar
    if (typeof user.linkedNickname === 'string') {
      return user.linkedNickname;
    }

    // Se for objeto com {gameName, tagLine}, montar displayName
    if (typeof user.linkedNickname === 'object' &&
      user.linkedNickname.gameName &&
      user.linkedNickname.tagLine) {
      // ✅ CORREÇÃO: Verificar se tagLine já contém # para evitar duplicação
      const tagLine = user.linkedNickname.tagLine.startsWith('#')
        ? user.linkedNickname.tagLine
        : `#${user.linkedNickname.tagLine}`;
      return `${user.linkedNickname.gameName}${tagLine}`;
    }

    // Verificar se tem linkedDisplayName (novo formato)
    if (user.linkedDisplayName && typeof user.linkedDisplayName === 'string') {
      return user.linkedDisplayName;
    }

    // Fallback para casos inesperados
    console.warn('⚠️ [Queue] linkedNickname em formato inesperado:', user.linkedNickname);
    return '[Vinculado]';
  }

  private discordReading: Promise<boolean> | null = null;
  private discordReadAt = 0;
  private checkingDiscord = false;

  /**
   * Relê o Discord deste PC (E323). Uma leitura por vez: nenhuma resposta velha passa na frente.
   * Devolve se a leitura valeu.
   */
  private findLocalDiscord(): Promise<boolean> {
    return this.discordReading ??= this.readLocalDiscord().finally(() => (this.discordReading = null));
  }

  private async readLocalDiscord(): Promise<boolean> {
    const app = (window as any).electronAPI;
    if (!app?.discordLocalUser) return false;
    this.discordReadAt = Date.now();
    const found = await app.discordLocalUser().catch(() => ({ closed: false }));
    // recusa ou demora: fica o último conhecido. App antigo não diz `closed`: conta como fechado
    if (!found?.success && found?.closed === false) return false;
    this.localDiscord.set(found?.success ? { id: found.id, username: found.username } : null);
    return true;
  }

  // Confirma pelo app o vínculo do Discord aberto neste PC com o jogador deste LoL (D2)
  async inviteToLink(user: any): Promise<void> {
    const player = this.currentPlayer();
    if (!player?.displayName) {
      void this.confirmation.tell('Abra o League of Legends e faça login para vincular sua conta.');
      return;
    }

    if (this.checkingDiscord) return; // a pergunta do primeiro clique ainda vem
    this.checkingDiscord = true;
    // a leitura que já estava no ar pode ser de antes da troca: espera e lê de novo
    await this.discordReading;
    const read = await this.findLocalDiscord();
    this.checkingDiscord = false;
    if (!read) {
      void this.confirmation.tell('Não deu para conferir o Discord deste PC. Tente de novo em instantes.');
      return;
    }
    const local = this.localDiscord();
    if (!local || user?.id !== local.id) {
      this.discordService.requestDiscordUsers();
      return;
    }
    const summonerName = player.displayName;
    if (!await this.confirmation.ask(`Vincular o Discord ${local.username} à conta ${summonerName}?`, 'Vincular')) {
      return;
    }
    if (this.localDiscord()?.id !== local.id) return; // trocou com a pergunta aberta
    const discordId = local.id;

    // Optimistic update: patch the user locally before the backend re-fetch arrives.
    // The component's comparison only checks IDs/length so it won't re-render on its
    // own when only linkedNickname changes — we force it here immediately.
    const patchedUsers = this.discordUsersOnline().map((u: any) =>
      u.id === discordId
        ? { ...u, linkedNickname: summonerName, hasAppOpen: true }
        : u
    );
    this.discordUsersOnline.set(patchedUsers);
    this.cdr.detectChanges();

    this.apiService.postDiscordAutoLink(discordId, local.username, summonerName)
      .subscribe({
        next: (_result: any) => {
          // Sincroniza com estado real do backend (confirma o vínculo)
          this.discordService.requestDiscordUsers();
        },
        error: (err: any) => {
          const detail = err?.error?.detail || err?.message || 'Erro desconhecido';
          console.error('[vincular] Falhou:', detail);
          // Reverter optimistic update em caso de erro
          this.discordService.requestDiscordUsers();
          void this.confirmation.tell(`Erro ao vincular: ${detail}`);
        }
      });
  }

  inviteToQueue(user: any): void {
    console.log('📝 [Queue] Backend gerencia convites:', user.username);
  }

  // ✅ NOVO: Iniciar timer para atualizar tempos dos jogadores na fila
  private startPlayersTimeUpdate(): void {
    // Atualizar a cada 1 segundo para mostrar tempos em tempo real
    this.playersTimeInterval = setInterval(() => {
      // Forçar detecção de mudanças para atualizar os tempos exibidos
      this.cdr.detectChanges();
    }, 1000);

    console.log('🔄 [Queue] Timer de atualização de tempos dos jogadores iniciado');
  }

  // ✅ NOVO: Parar timer de atualização de tempos
  private stopPlayersTimeUpdate(): void {
    if (this.playersTimeInterval) {
      clearInterval(this.playersTimeInterval);
      this.playersTimeInterval = undefined;
      console.log('🛑 [Queue] Timer de atualização de tempos dos jogadores parado');
    }
  }

  // =============================================================================
  // ✅ NOVO: VERIFICAÇÃO DE PARTIDA ATIVA (RECONEXÃO AUTOMÁTICA)
  // =============================================================================

  /**
   * ✅ NOVO: Inicia verificação periódica de partida ativa
   * Usado para reconectar player que fechou Electron durante draft/game
   */
  private startActiveMatchCheck(): void {
    const currentPlayerValue = this.currentPlayer();
    if (!currentPlayerValue?.displayName && !currentPlayerValue?.summonerName) {
      console.warn('⚠️ [Queue] currentPlayer não definido, scheduler não iniciado');
      return;
    }

    // ✅ CRÍTICO: NÃO iniciar se já estamos em draft/game!
    if (this.inDraftPhase() || this.inGamePhase()) {
      console.log('⏭️ [Queue] JÁ em draft/game, não iniciando active match check');
      return;
    }

    const summonerName = currentPlayerValue.displayName || currentPlayerValue.summonerName;
    console.log('✅ [Queue] Iniciando verificação de partida ativa (5s) para:', summonerName);

    // ✅ CRÍTICO: DELAY na primeira verificação para garantir que @Input() foram definidos!
    // Isso evita que o check execute ANTES de inDraftPhase/inGamePhase serem passados do pai
    setTimeout(() => {
      this.checkForActiveMatch();
    }, 500); // 500ms de delay para inputs serem definidos

    // ✅ Verificações periódicas
    this.activeMatchCheckInterval = globalThis.setInterval(() => {
      this.checkForActiveMatch();
    }, this.ACTIVE_MATCH_CHECK_INTERVAL_MS);
  }

  /**
   * ✅ NOVO: Para verificação periódica
   */
  private stopActiveMatchCheck(): void {
    if (this.activeMatchCheckInterval) {
      clearInterval(this.activeMatchCheckInterval);
      this.activeMatchCheckInterval = undefined;
      console.log('🛑 [Queue] Verificação de partida ativa interrompida');
    }
  }

  /**
   * ✅ NOVO: Verifica se player tem partida ativa e redireciona automaticamente
   */
  private async checkForActiveMatch(): Promise<void> {
    const currentPlayerValue = this.currentPlayer();
    if (!currentPlayerValue?.displayName && !currentPlayerValue?.summonerName) {
      return;
    }

    // ✅ CRÍTICO: NÃO verificar se já estamos em draft/game!
    // Isso evita loops de reload e crashes quando o componente Queue está em segundo plano
    if (this.inDraftPhase() || this.inGamePhase()) {
      console.debug('⏭️ [Queue] JÁ em draft/game, pulando verificação de active match');
      return;
    }

    try {
      const summonerName = currentPlayerValue.displayName || currentPlayerValue.summonerName;

      // ✅ Chamar endpoint backend com validação e Redis
      const baseUrl = this.apiService.getBaseUrl().replace(/\/+$/, '');
      const response = await fetch(
        `${baseUrl}/queue/my-active-match?summonerName=${encodeURIComponent(summonerName)}`,
        {
          method: 'GET',
          headers: {
            'X-Summoner-Name': headerName(summonerName),
            ...this.apiService.getAuthenticatedHeaders(),
          }
        }
      );

      if (response.status === 404) {
        // ✅ Nenhuma partida ativa, tudo OK
        return;
      }

      if (!response.ok) {
        console.warn('⚠️ [Queue] Erro ao verificar partida ativa:', response.status);
        return;
      }

      const activeMatch = await response.json();

      if (activeMatch?.id) {
        console.log('🎮 [Queue] PARTIDA ATIVA DETECTADA:', activeMatch);

        // ✅ Redirecionar baseado no status
        this.redirectToActiveMatch(activeMatch);
      }

    } catch (error) {
      // ✅ Silenciar erro para não poluir console (rede pode estar instável)
      console.debug('❌ [Queue] Erro ao verificar partida ativa:', error);
    }
  }

  /**
   * ✅ NOVO: Redireciona para a tela correta baseado no status da partida
   * ⚠️ CRÍTICO: NÃO dá reload! O app.ts gerencia a restauração via checkAndRestoreActiveMatch
   */
  private redirectToActiveMatch(match: any): void {
    const status = match.status?.toUpperCase();
    const matchId = match.id;

    console.log(`🚀 [Queue] Partida ativa detectada: ${matchId} (status: ${status})`);
    console.log('ℹ️ [Queue] A restauração será gerenciada pelo app.ts via my-active-match');

    // ✅ Parar verificação (não precisa mais)
    this.stopActiveMatchCheck();

    // ✅ NÃO dar reload! O app.ts já tem lógica de restauração via:
    // - identifyCurrentPlayerOnConnect() → checkAndRestoreActiveMatch()
    // - Isso evita loops de reload e crashes

    // Apenas logar para debug
    if (status === 'MATCH_FOUND' || status === 'ACCEPTING') {
      console.log('→ [Queue] Match found detectado, deixando app.ts gerenciar');
    } else if (status === 'ACCEPTED') {
      console.log('→ [Queue] Match aceito, transição para draft em andamento, deixando app.ts gerenciar');
    } else if (status === 'DRAFT' || status === 'DRAFTING') {
      console.log('→ [Queue] Draft detectado, deixando app.ts gerenciar');
    } else if (status === 'IN_PROGRESS' || status === 'GAME') {
      console.log('→ [Queue] Game in progress detectado, deixando app.ts gerenciar');
    } else {
      console.warn(`⚠️ [Queue] Status desconhecido: ${status}`);
    }
  }

}
