import { Component, OnInit, OnDestroy, ChangeDetectorRef, ChangeDetectionStrategy, OnChanges, SimpleChanges, input, output, viewChild, signal, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { ChampionService } from '../../services/champion.service';
import { DataDragonService } from '../../services/data-dragon.service';
import { BotService } from '../../services/bot.service';
import { DraftanyModalComponent } from './draft-champion-modal';
import { DraftConfirmationModalComponent } from './draft-confirmation-modal';
import { DraftPlayerHelpModalComponent } from './draft-player-help-modal';
import { SpectatorsModalComponent } from '../spectators-modal/spectators-modal.component';
import { firstValueFrom, Subscription } from 'rxjs';
import { ApiService } from '../../services/api';
import { ElectronEventsService } from '../../services/electron-events.service';
import { AudioService } from '../../services/audio.service';

// ✅ MELHORADO: Sistema de logs mais robusto
function logDraft(...args: any[]) {
  // ✅ DESABILITADO: Salvamento de logs em arquivo (por solicitação do usuário)
  // Apenas console.log para debug no DevTools
  console.log('[DraftPickBan]', ...args);
}

// ✅ DESABILITADO: Salvamento de logs em arquivo (por solicitação do usuário)
function saveLogToRoot(message: string, filename: string = 'draft-debug.log') {
  // Apenas no console, sem salvar em arquivo
  console.log(`[SaveLog]`, message);
}

// ✅ NOVO: Instância GLOBAL de áudio para evitar múltiplas músicas tocando simultaneamente
// Audio is now managed by AudioService

@Component({
  selector: 'app-draft-pick-ban',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    DraftanyModalComponent,
    DraftConfirmationModalComponent,
    DraftPlayerHelpModalComponent,
    SpectatorsModalComponent
  ],
  templateUrl: './draft-pick-ban.html',
  styleUrl: './draft-pick-ban.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class DraftPickBanComponent implements OnInit, OnDestroy, OnChanges {
  // ✅ SIGNALS: Inputs convertidos para a nova API
  matchData = input<any>(null);
  currentPlayer = input<any>(null);

  // ✅ SIGNALS: Outputs convertidos para a nova API
  draftComplete = output<any>();
  onPickBanComplete = output<any>();
  onPickBanCancel = output<void>();
  onOpenanyModal = output<void>();
  onOpenConfirmationModal = output<void>();

  // ✅ SIGNALS: ViewChild convertido para a nova API
  confirmationModal = viewChild<DraftConfirmationModalComponent>('confirmationModal');

  // ✅ SIGNALS: Estados internos convertidos para signal()
  session = signal<any>(null);
  champions = signal<any[]>([]);
  championsByRole = signal<any>({});
  showChampionModal = signal<boolean>(false);
  showConfirmationModal = signal<boolean>(false);
  confirmationData = signal<any>(null);
  isMyTurn = signal<boolean>(false);
  isWaitingBackend = signal<boolean>(false);
  timeRemaining = signal<number>(30);
  matchId = signal<number | null>(null);
  currentPlayerTurn = signal<any>(null);
  realTimeSyncTimer = signal<number | null>(null);
  championsLoaded = signal<boolean>(false);

  // ✅ SIGNALS: Propriedades para modo de edição
  isEditingMode = signal<boolean>(false);
  currentEditingPlayer = signal<{ playerId: string, phaseIndex: number } | null>(null);

  // ✅ SIGNALS: Controle do modal de ajuda do jogador
  showPlayerHelpModal = signal<boolean>(false);
  selectedPlayerForHelp = signal<string>('');
  selectedPlayerNameForHelp = signal<string>('');

  // ✅ SIGNALS: Controle do modal de espectadores
  showSpectatorsModal = signal<boolean>(false);

  // ✅ SIGNALS: Controle de som do draft
  isSoundMuted = signal<boolean>(false);

  // ✅ Propriedades privadas que não precisam ser signals (não afetam UI)
  private ngOnChangesDebounceTimer: number | null = null;
  private isInitializing: boolean = false;
  private lastMatchDataHash: string = '';
  private updateInProgress: boolean = false;
  private timerUpdateInterval: any = null;
  private readonly draftAudio: HTMLAudioElement | null = null;
  private audioInitialized: boolean = false;

  // ✅ SIGNALS: Computed signals para valores derivados
  draftMatchId = computed<number | undefined>(() => {
    // Tentar todas as propriedades possíveis onde o backend pode enviar o ID
    const sessionValue = this.session();
    return sessionValue?.matchId ||
      (sessionValue as any)?.id ||
      this.matchId();
  });

  summonerName = computed<string>(() => {
    const player = this.currentPlayer();
    if (!player) return '';

    // Prioridade 1: displayName
    if (player.displayName) {
      return player.displayName;
    }

    // Prioridade 2: gameName#tagLine
    if (player.gameName && player.tagLine) {
      return `${player.gameName}#${player.tagLine}`;
    }

    // Prioridade 3: summonerName
    if (player.summonerName) {
      return player.summonerName;
    }

    return '';
  });

  // ✅ NOVO: Array para gerenciar subscrições de observables
  private subscriptions: Subscription[] = [];

  // ✅ SIGNALS: Injeção de dependências com inject()
  private readonly championService = inject(ChampionService);
  public readonly dataDragon = inject(DataDragonService);
  private readonly botService = inject(BotService);
  private readonly cdr = inject(ChangeDetectorRef);
  private readonly http = inject(HttpClient);
  private readonly apiService = inject(ApiService);
  private readonly electronEvents = inject(ElectronEventsService);
  private readonly audioService = inject(AudioService);
  private readonly baseUrl: string = this.apiService.getBaseUrl();

  // ✅ SIGNALS: Constructor removido - inicialização inline
  // Preservado apenas o log que estava no constructor
  constructor() {
    logDraft('[DraftPickBan] Constructor inicializado');
  }

  ngOnInit() {
    const initId = Math.random().toString(36).substring(7);
    console.log(`[DraftPickBan] 🚀 ngOnInit - ID: ${initId}`);
    logDraft(`[DraftPickBan] ngOnInit iniciado`);

    // Parar som de match_found
    this.audioService.stopMatchFound();

    // ✅ SIGNALS: Sincronizar estado de mute
    this.isSoundMuted.set(this.audioService.isDraftMuted());

    // ❌ REMOVIDO TEMPORARIAMENTE: Audio initialization causing crashes
    // this.initializeDraftAudio();

    this.isInitializing = true;
    this.loadChampionsForDraft();
    this.setupBackendListeners();
    this.startTimerUpdateInterval();

    // ✅ SIGNALS: Verificar se matchData tem valor
    if (this.matchData()) {
      setTimeout(() => this.finishInitialization(), 200);
    } else {
      this.finishInitialization();
    }
  }

  /**
   * ✅ MÉTODO DEDICADO: Inicialização de áudio (idempotente)
   * - Pode ser chamado múltiplas vezes sem problemas
   * - Usa AudioService que já gerencia instância única
   * - Timestamp vem do matchData ou session
   */
  private initializeDraftAudio(): void {
    // ✅ PROTEÇÃO: AudioService já gerencia instância única, mas verificamos flag local
    if (this.audioInitialized) {
      console.log('[DraftPickBan] 🎵 Áudio já inicializado - ignorando');
      return;
    }

    // ✅ SIGNALS: BUSCAR TIMESTAMP: Priorizar matchData, fallback para session
    const matchDataValue = this.matchData();
    const sessionValue = this.session();
    const draftStartTimestamp = matchDataValue?.draftStartTimestamp ||
      (sessionValue as any)?.draftStartTimestamp ||
      (sessionValue as any)?.lastActionStartMs;

    console.log('[DraftPickBan] 🎵 Inicializando áudio do draft', {
      hasTimestamp: !!draftStartTimestamp,
      timestamp: draftStartTimestamp,
      source: matchDataValue?.draftStartTimestamp ? 'matchData' :
        (sessionValue as any)?.draftStartTimestamp ? 'session.draftStartTimestamp' :
          (sessionValue as any)?.lastActionStartMs ? 'session.lastActionStartMs' : 'none'
    });

    // ✅ MARCAR COMO INICIALIZADO (evita múltiplas tentativas)
    this.audioInitialized = true;

    // ✅ INICIAR EM BACKGROUND (não bloqueia UI, não causa crash)
    setTimeout(() => {
      this.audioService.playDraftMusic(draftStartTimestamp).catch(err => {
        console.error('[DraftPickBan] ❌ Erro ao iniciar áudio:', err);
        // ✅ RETRY: Se falhar, permitir nova tentativa
        this.audioInitialized = false;
      });
    }, 100);
  }

  private finishInitialization(): void {
    try {
      // ✅ SIGNALS: Obter valor do matchData
      const matchDataValue = this.matchData();
      if (matchDataValue) {
        logDraft('🚀 [DraftPickBan] matchData recebido:', matchDataValue);
        saveLogToRoot(`🚀 [finishInitialization] matchData recebido`);

        // ✅ SIGNALS: Garantir que matchId seja sempre definido
        const newMatchId = matchDataValue.matchId || matchDataValue.id || null;
        this.matchId.set(newMatchId);
        saveLogToRoot(`🚀 [finishInitialization] matchId definido: ${newMatchId}`);

        // ✅ SIGNALS: Só inicializar se session não foi criada por ngOnChanges
        if (!this.session()) {
          saveLogToRoot(`🚀 [finishInitialization] Session não existe - inicializando`);
          this.initializeSessionFromMatchData();
        } else {
          saveLogToRoot(`✅ [finishInitialization] Session já existe - pulando inicialização`);
        }

        // ✅ NOVO: Tentar recuperar backup se disponível
        this.tryRestoreFromBackup();

        // ✅ Carregar campeões
        this.loadChampions();

        // ✅ Iniciar sincronização periódica da sessão
        this.startSessionSync();

        // ✅ SIGNALS: Garantir que o estado inicial seja processado
        setTimeout(() => {
          if (this.session()) {
            saveLogToRoot(`🔄 [finishInitialization] Processando estado inicial do draft`);
            this.updateDraftState();
          }
        }, 200);
      } else {
        saveLogToRoot(`❌ [finishInitialization] matchData não recebido`);
      }
    } finally {
      // ✅ NOVO: Marcar inicialização como concluída
      this.isInitializing = false;
      saveLogToRoot(`✅ [finishInitialization] Inicialização concluída`);
    }
  }

  ngOnDestroy() {
    console.log('[DraftPickBan] 🛑 ngOnDestroy');
    logDraft('[DraftPickBan] ngOnDestroy');

    // ✅ PARAR ÁUDIO DO DRAFT
    this.audioService.stopDraftMusic();

    // Limpar subscrições
    this.subscriptions.forEach(sub => sub.unsubscribe());
    this.subscriptions = [];

    // ✅ SIGNALS: Fechar modal de ajuda se estiver aberto
    if (this.showPlayerHelpModal()) {
      this.showPlayerHelpModal.set(false);
      saveLogToRoot(`🔄 [ngOnDestroy] Modal de ajuda fechado`);
    }

    // ✅ SIGNALS: Preservar dados importantes antes da destruição
    const sessionValue = this.session();
    if (sessionValue?.actions?.length > 0) {
      saveLogToRoot(`💾 [ngOnDestroy] Preservando ${sessionValue.actions.length} ações do draft antes da destruição`);
      saveLogToRoot(`💾 [ngOnDestroy] Ações preservadas: ${JSON.stringify(sessionValue.actions.map((a: any) => ({ champion: a.champion?.name, action: a.action, player: a.playerName })))}`);

      // ❌ REMOVIDO: localStorage backup
      // Backend via Redis é a fonte ÚNICA da verdade
      // localStorage pode ter dados desatualizados e causar dessincronização
      saveLogToRoot(`✅ [ngOnDestroy] Draft finalizado - dados no backend (Redis/MySQL)`);
    }

    // ✅ NOVO: Limpar timers de debounce
    if (this.ngOnChangesDebounceTimer) {
      clearTimeout(this.ngOnChangesDebounceTimer);
      this.ngOnChangesDebounceTimer = null;
    }

    // ✅ CORREÇÃO: Parar interval de atualização do timer
    this.stopTimerUpdateInterval();

    this.stopSessionSync();
    saveLogToRoot(`✅ [ngOnDestroy] Componente destruído com sucesso`);
    logDraft('[DraftPickBan] === ngOnDestroy CONCLUÍDO ===');
  }

  ngOnChanges(changes: SimpleChanges) {
    // ✅ CRÍTICO: Processar imediatamente (sem debounce) para OnPush funcionar
    console.log('🔥🔥🔥 [ngOnChanges] CHAMADO!', {
      hasMatchData: !!changes['matchData'],
      matchDataValue: changes['matchData']?.currentValue,
      currentAction: changes['matchData']?.currentValue?.currentAction,
      currentPlayer: changes['matchData']?.currentValue?.currentPlayer,
      timeRemaining: changes['matchData']?.currentValue?.timeRemaining,
      previousValue: changes['matchData']?.previousValue?.currentAction,
      isFirstChange: changes['matchData']?.firstChange
    });

    // ❌ REMOVIDO: Qualquer lógica de áudio que possa causar crash
    // Audio será inicializado via event listener draft_starting

    this.processNgOnChanges(changes);

    // ✅ DESABILITADO: Debouncing estava atrasando a atualização
    /*
    if (this.ngOnChangesDebounceTimer) {
      clearTimeout(this.ngOnChangesDebounceTimer);
    }
    this.ngOnChangesDebounceTimer = window.setTimeout(() => {
      this.processNgOnChanges(changes);
    }, 50);
    */
  }

  private processNgOnChanges(changes: SimpleChanges) {
    if (this.updateInProgress) {
      saveLogToRoot(`⚠️ [processNgOnChanges] Update em progresso - ignorando mudança`);
      return;
    }

    if (changes['matchData']?.currentValue) {
      const currentValue = changes['matchData'].currentValue;

      // ✅ CORREÇÃO: Comparar propriedades críticas + campeões selecionados
      // Isso previne ignorar atualizações quando apenas currentAction/currentPlayer mudam
      // E TAMBÉM detecta quando campeões são alterados via changePick (draft finalizado)
      const criticalProperties = {
        currentAction: currentValue.currentAction,
        currentIndex: currentValue.currentIndex,
        currentPlayer: currentValue.currentPlayer,
        timeRemaining: currentValue.timeRemaining,
        currentPhase: currentValue.currentPhase,
        currentTeam: currentValue.currentTeam,
        // ✅ CRÍTICO: Incluir picks/bans para detectar changePick APÓS draft finalizado
        blueAllPicks: currentValue.teams?.blue?.allPicks || [],
        redAllPicks: currentValue.teams?.red?.allPicks || [],
        blueAllBans: currentValue.teams?.blue?.allBans || [],
        redAllBans: currentValue.teams?.red?.allBans || []
      };
      const criticalHash = JSON.stringify(criticalProperties);

      console.log('🔍 [processNgOnChanges] criticalProperties:', {
        currentAction: criticalProperties.currentAction,
        bluePicksCount: criticalProperties.blueAllPicks.length,
        redPicksCount: criticalProperties.redAllPicks.length,
        blueAllPicks: criticalProperties.blueAllPicks,
        redAllPicks: criticalProperties.redAllPicks
      });

      if (criticalHash === this.lastMatchDataHash) {
        saveLogToRoot(`⏭️ [processNgOnChanges] Dados idênticos (propriedades críticas + campeões) - ignorando`);
        return;
      }
      console.log('✅ [processNgOnChanges] Hash mudou - processando atualização');
      this.lastMatchDataHash = criticalHash;

      logDraft('🔄 [DraftPickBan] === ngOnChanges CHAMADO ===');
      saveLogToRoot(`🔄 [processNgOnChanges] matchData alterado (criticalHash: ${criticalHash.substring(0, 40)}...)`);

      this.updateInProgress = true;

      try {
        // ✅ SIGNALS: Garantir que matchId seja sempre atualizado
        const newMatchId = currentValue.matchId || currentValue.id || null;
        const currentMatchIdValue = this.matchId();
        if (newMatchId !== currentMatchIdValue) {
          this.matchId.set(newMatchId);
          saveLogToRoot(`🔄 [processNgOnChanges] matchId atualizado: ${newMatchId}`);
        }

        // ✅ SIGNALS: Só inicializar se não estivermos no meio de uma inicialização
        const sessionValue = this.session();
        if (!sessionValue || (sessionValue.currentAction === undefined && !this.isInitializing)) {
          saveLogToRoot(`🔄 [processNgOnChanges] Session não existe ou sem currentAction - inicializando`);

          // ✅ Chamar método que faz mapeamento correto de team1/team2 → blueTeam/redTeam
          this.initializeSessionFromMatchData();

          saveLogToRoot(`✅ [processNgOnChanges] Session inicializada via initializeSessionFromMatchData: matchId=${newMatchId}`);
          const newSessionValue = this.session();
          saveLogToRoot(`  - blueTeam: ${newSessionValue?.blueTeam?.length || 0} jogadores`);
          saveLogToRoot(`  - redTeam: ${newSessionValue?.redTeam?.length || 0} jogadores`);

          this.updateDraftState();
        } else {
          // ✅ SIGNALS: Mesclar novos dados com os existentes, mas PERMITIR atualização de currentAction e phases
          const oldSessionValue = this.session();
          const oldBlueTeam = oldSessionValue.blueTeam || [];
          const oldRedTeam = oldSessionValue.redTeam || [];

          // ✅ LOGS DETALHADOS para debug
          console.log('🔍 [processNgOnChanges] currentValue recebido:', {
            hasPhases: !!currentValue.phases,
            phasesLength: currentValue.phases?.length || 0,
            hasActions: !!currentValue.actions,
            actionsLength: currentValue.actions?.length || 0,
            currentAction: currentValue.currentAction,
            currentIndex: currentValue.currentIndex,
            currentPlayer: currentValue.currentPlayer,
            phasesFirst3: currentValue.phases?.slice(0, 3) || []
          });

          // ✅ SIGNALS: Criar novo objeto de sessão (imutável)
          const newSession = {
            ...oldSessionValue,
            ...currentValue,
            // ✅ ATUALIZAR phases/actions se vierem novos valores com elementos
            phases: (currentValue.phases && currentValue.phases.length > 0) ? currentValue.phases :
              (currentValue.actions && currentValue.actions.length > 0) ? currentValue.actions :
                (oldSessionValue.phases && oldSessionValue.phases.length > 0) ? oldSessionValue.phases : [],
            // ✅ ATUALIZAR currentAction se vier novo valor
            currentAction: currentValue.currentAction !== undefined ? currentValue.currentAction :
              currentValue.currentIndex !== undefined ? currentValue.currentIndex :
                oldSessionValue.currentAction,
            // ✅ ATUALIZAR currentPlayer se vier novo valor
            currentPlayer: currentValue.currentPlayer !== undefined ? currentValue.currentPlayer : oldSessionValue.currentPlayer,
            // ✅ PRESERVAR times se não vierem novos
            blueTeam: (currentValue.blueTeam && currentValue.blueTeam.length > 0) ? currentValue.blueTeam :
              (currentValue.team1 && currentValue.team1.length > 0) ? currentValue.team1 :
                oldBlueTeam,
            redTeam: (currentValue.redTeam && currentValue.redTeam.length > 0) ? currentValue.redTeam :
              (currentValue.team2 && currentValue.team2.length > 0) ? currentValue.team2 :
                oldRedTeam,
            // ✅ CRÍTICO: Preservar estrutura teams
            teams: currentValue.teams || oldSessionValue?.teams
          };

          // ✅ SIGNALS: Atualizar o signal da session
          this.session.set(newSession);

          // ✅ SIGNALS: Atualizar timer via @Input (OnPush funciona)
          if (currentValue.timeRemaining !== undefined) {
            this.timeRemaining.set(currentValue.timeRemaining);
            console.log(`⏰ [processNgOnChanges] Timer atualizado via @Input: ${currentValue.timeRemaining}s`);
            saveLogToRoot(`⏰ [processNgOnChanges] Timer atualizado via @Input matchData: ${currentValue.timeRemaining}s`);
            // ✅ CRÍTICO: markForCheck para OnPush (ngOnChanges já dispara detecção, mas garantimos)
            this.cdr.markForCheck();
          } else {
            console.warn(`⚠️ [processNgOnChanges] matchData SEM timeRemaining!`, currentValue);
            saveLogToRoot(`⚠️ [processNgOnChanges] matchData veio SEM timeRemaining: ${JSON.stringify(currentValue)}`);
          }

          // ✅ SIGNALS: NOVA ESTRUTURA HIERÁRQUICA: Processar teams.blue/red se existirem
          if (currentValue.teams) {
            console.log('🔨 [processNgOnChanges] Estrutura hierárquica detectada:', {
              hasBlue: !!currentValue.teams.blue,
              hasRed: !!currentValue.teams.red,
              bluePlayers: currentValue.teams.blue?.players?.length || 0,
              redPlayers: currentValue.teams.red?.players?.length || 0,
              blueAllPicks: currentValue.teams.blue?.allPicks || [],
              redAllPicks: currentValue.teams.red?.allPicks || [],
              currentPhase: currentValue.currentPhase,
              currentTeam: currentValue.currentTeam
            });

            // ✅ CRÍTICO: SEMPRE criar novas referências PROFUNDAS para teams
            // Isso garante que mudanças em allPicks/allBans sejam detectadas pelo OnPush
            const newBlue = currentValue.teams.blue ? {
              ...currentValue.teams.blue,
              players: currentValue.teams.blue.players ? [...currentValue.teams.blue.players] : [],
              allBans: currentValue.teams.blue.allBans ? [...currentValue.teams.blue.allBans] : [],
              allPicks: currentValue.teams.blue.allPicks ? [...currentValue.teams.blue.allPicks] : []
            } : this.session()?.teams?.blue;

            const newRed = currentValue.teams.red ? {
              ...currentValue.teams.red,
              players: currentValue.teams.red.players ? [...currentValue.teams.red.players] : [],
              allBans: currentValue.teams.red.allBans ? [...currentValue.teams.red.allBans] : [],
              allPicks: currentValue.teams.red.allPicks ? [...currentValue.teams.red.allPicks] : []
            } : this.session()?.teams?.red;

            // ✅ SIGNALS: Atualizar estrutura hierárquica na session (imutável)
            const updatedSession = {
              ...this.session(),
              teams: {
                blue: newBlue,
                red: newRed
              },
              currentPhase: currentValue.currentPhase,
              currentTeam: currentValue.currentTeam,
              currentActionType: currentValue.currentActionType
            };

            // ✅ ATUALIZAR blueTeam/redTeam a partir da estrutura hierárquica
            if (currentValue.teams.blue?.players?.length > 0) {
              updatedSession.blueTeam = currentValue.teams.blue.players;
            }
            if (currentValue.teams.red?.players?.length > 0) {
              updatedSession.redTeam = currentValue.teams.red.players;
            }

            // ✅ SIGNALS: Aplicar as mudanças
            this.session.set(updatedSession);

            console.log('✅ [processNgOnChanges] Estrutura hierárquica processada COM NOVAS REFERÊNCIAS:', {
              blueTeamSize: updatedSession.blueTeam?.length || 0,
              redTeamSize: updatedSession.redTeam?.length || 0,
              bluePicksCount: updatedSession.teams?.blue?.allPicks?.length || 0,
              redPicksCount: updatedSession.teams?.red?.allPicks?.length || 0,
              currentPhase: updatedSession.currentPhase,
              currentTeam: updatedSession.currentTeam
            });
          }

          // ✅ SIGNALS: Log da session após atualização
          const finalSession = this.session();
          console.log('✅ [processNgOnChanges] Session após atualização:', {
            phasesLength: finalSession.phases?.length || 0,
            currentAction: finalSession.currentAction,
            currentPlayer: finalSession.currentPlayer,
            hasTeams: !!finalSession.teams,
            timeRemaining: this.timeRemaining(),
            phasesFirst3: finalSession.phases?.slice(0, 3) || []
          });

          saveLogToRoot(`⏭️ [processNgOnChanges] Session atualizada: currentAction=${finalSession.currentAction}, currentPlayer=${finalSession.currentPlayer}, phases=${finalSession.phases?.length || 0}`);

          // ✅ CRÍTICO: Chamar updateDraftState() para verificar se é o turno do jogador
          this.updateDraftState();
        }
      } finally {
        this.updateInProgress = false;
      }
    }

    if (changes['currentPlayer']) {
      const currentValue = changes['currentPlayer'].currentValue;
      saveLogToRoot(`🔄 [processNgOnChanges] currentPlayer alterado: ${JSON.stringify(currentValue)}`);
    }
  }

  // ✅ CONFIGURAÇÃO DE LISTENERS DO BACKEND
  private setupBackendListeners(): void {
    console.log('🎯 [setupBackendListeners] Configurando listeners - matchId atual:', this.matchId);

    // ✅ CORREÇÃO: Usar Observable do ElectronEventsService ao invés de document.addEventListener
    // Listener para mensagens de timer via ElectronEvents (padrão correto)
    this.subscriptions.push(
      this.electronEvents.draftTimer$.subscribe((data: any) => {
        if (!data) return;

        // ✅ SIGNALS: Obter matchId atual
        const componentMatchId = Number(this.matchId());

        console.log('⏰⏰⏰ [draftTimer$] EVENTO RECEBIDO via ElectronEventsService!', {
          eventMatchId: data.matchId,
          componentMatchId: componentMatchId,
          timeRemaining: data.timeRemaining,
          matches: data.matchId === componentMatchId
        });

        // ✅ CRÍTICO: Comparar como números (converter strings)
        const eventMatchId = Number(data.matchId);

        if (eventMatchId === componentMatchId) {
          console.log('✅ [draftTimer$] MatchId BATE! Atualizando timer...');
          logDraft('⏰ [DraftPickBan] Timer atualizado via ElectronEvents:', data);
          this.updateTimerFromBackend(data);
        } else {
          console.warn('⚠️ [draftTimer$] MatchId NÃO BATE!', {
            eventMatchId,
            componentMatchId,
            eventType: typeof data.matchId,
            componentType: typeof componentMatchId
          });
        }
      })
    );

    // ✅ SIGNALS: Listener para timeouts via WebSocket
    document.addEventListener('draftTimeout', (event: any) => {
      const currentMatchId = this.matchId();
      if (event.detail?.matchId === currentMatchId) {
        logDraft('⏰ [DraftPickBan] Timeout recebido via WebSocket:', event.detail);
        this.handleDraftTimeout(event.detail);
      }
    });

    // ✅ CRÍTICO: Listener para draft-updated (AÇÕES COMPLETAS)
    this.subscriptions.push(
      this.electronEvents.draftUpdated$.subscribe((data: any) => {
        // #region agent log
        fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:605', message: 'draftUpdated$: recebido', data: { matchId: data?.matchId, currentMatchId: this.matchId(), currentAction: data?.currentAction, timeRemaining: data?.timeRemaining }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'C' }) }).catch(() => { });
        // #endregion
        // ✅ SIGNALS: Obter matchId atual
        const currentMatchId = this.matchId();
        if (data && data.matchId === currentMatchId) {
          console.log('✅✅✅ [draftUpdated$] EVENTO RECEBIDO via ElectronEventsService!', {
            matchId: data.matchId,
            currentPlayer: data.currentPlayer,
            currentAction: data.currentAction,
            hasPhases: !!(data.phases || data.actions)
          });

          // ✅ SIGNALS: Atualizar session completo com ações (CRIAR NOVA REFERÊNCIA para OnPush)
          // ✅ CRÍTICO: Criar nova referência completa para que o modal de confirmação detecte mudanças
          const currentSession = this.session();
          const newSession = {
            ...currentSession,
            id: data.id || currentSession.id,
            matchId: data.matchId || currentSession.matchId,
            phase: data.phase || currentSession.phase,
            phases: data.phases || data.actions || currentSession.phases,
            actions: data.phases || data.actions || currentSession.actions,
            currentAction: data.currentAction !== undefined ? data.currentAction : currentSession.currentAction,
            currentIndex: data.currentIndex !== undefined ? data.currentIndex : currentSession.currentIndex,
            currentPlayer: data.currentPlayer || currentSession.currentPlayer,
            teams: data.teams ? { ...data.teams } : currentSession.teams, // ✅ NOVA REFERÊNCIA para teams também
            blueTeam: data.blueTeam || currentSession.blueTeam,
            redTeam: data.redTeam || currentSession.redTeam
          };

          // ✅ CRÍTICO: Se teams foi atualizado, criar nova referência para arrays também
          // ✅ CORREÇÃO: Construir ambos blue E red juntos para não perder referências
          if (data.teams) {
            const newBlue = data.teams.blue ? {
              ...data.teams.blue,
              players: data.teams.blue.players ? [...data.teams.blue.players] : [],
              allBans: data.teams.blue.allBans ? [...data.teams.blue.allBans] : [],
              allPicks: data.teams.blue.allPicks ? [...data.teams.blue.allPicks] : []
            } : currentSession.teams?.blue;

            const newRed = data.teams.red ? {
              ...data.teams.red,
              players: data.teams.red.players ? [...data.teams.red.players] : [],
              allBans: data.teams.red.allBans ? [...data.teams.red.allBans] : [],
              allPicks: data.teams.red.allPicks ? [...data.teams.red.allPicks] : []
            } : currentSession.teams?.red;

            // ✅ CRÍTICO: Atribuir ambos de uma vez para não perder referências
            newSession.teams = {
              blue: newBlue,
              red: newRed
            };
          }

          // ✅ SIGNALS: Aplicar as mudanças
          this.session.set(newSession);

          console.log('✅ [draftUpdated$] Session atualizado:', {
            phases: newSession.phases?.length || 0,
            currentAction: newSession.currentAction,
            currentPlayer: newSession.currentPlayer,
            draftStartTimestamp: data.draftStartTimestamp
          });

          // ✅ INICIALIZAR ÁUDIO: Garantir que áudio está tocando (idempotente)
          // Buscar timestamp de múltiplas fontes (prioridade: data → session → lastActionStartMs)
          const timestamp = data.draftStartTimestamp ||
            (this.session as any)?.draftStartTimestamp ||
            (this.session as any)?.lastActionStartMs;

          if (timestamp && !this.audioInitialized) {
            console.log('[DraftPickBan] � draft_updated: Inicializando áudio (primeira vez)', {
              timestamp,
              source: data.draftStartTimestamp ? 'data.draftStartTimestamp' :
                (this.session as any)?.draftStartTimestamp ? 'session.draftStartTimestamp' :
                  'session.lastActionStartMs'
            });

            this.audioInitialized = true;

            // ✅ Background execution para não bloquear thread
            setTimeout(() => {
              this.audioService.playDraftMusic(timestamp).catch(err => {
                console.error('[DraftPickBan] ❌ Erro ao iniciar áudio:', err);
                this.audioInitialized = false; // Permitir retry
              });
            }, 100);
          } else if (timestamp && this.audioInitialized) {
            console.log('[DraftPickBan] 🎵 draft_updated: Áudio já inicializado - ignorando');
          }

          // ✅ CRÍTICO: Chamar updateDraftState() para verificar se é o turno do jogador
          this.updateDraftState();

          // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateDraftState já chama detectChanges quando necessário)
          this.cdr.markForCheck();
        }
      })
    );

    // Listener para draftUpdate via WebSocket (TIMER)
    document.addEventListener('draftUpdate', (event: any) => {
      console.log('🔄🔄🔄 [draftUpdate] EVENTO RECEBIDO!', {
        eventMatchId: event.detail?.matchId,
        componentMatchId: this.matchId,
        hasPhases: !!(event.detail?.phases || event.detail?.actions),
        currentAction: event.detail?.currentAction,
        currentIndex: event.detail?.currentIndex,
        currentPlayer: event.detail?.currentPlayer,
        timeRemaining: event.detail?.timeRemaining,
        timeRemainingMs: event.detail?.timeRemainingMs,
        remainingMs: event.detail?.remainingMs,
        matches: event.detail?.matchId === this.matchId
      });
      console.log('⏰⏰⏰ [draftUpdate] TIMER VALUES:', {
        timeRemaining: event.detail?.timeRemaining,
        timeRemainingMs: event.detail?.timeRemainingMs,
        remainingMs: event.detail?.remainingMs,
        hasTimeRemaining: event.detail?.timeRemaining !== undefined,
        typeofTimeRemaining: typeof event.detail?.timeRemaining
      });

      // ✅ CRÍTICO: Comparar como números (converter strings)
      const eventMatchId = Number(event.detail?.matchId);
      const componentMatchId = Number(this.matchId());

      if (eventMatchId === componentMatchId) {
        console.log('✅ [draftUpdate] MatchId BATE! Processando update...');
        logDraft('🔄 [DraftPickBan] draftUpdate recebido via WebSocket:', event.detail);
        saveLogToRoot(`🚀 [WebSocket] draftUpdate recebido - atualizando session diretamente`);

        // ✅ SIGNALS: Atualizar session diretamente como fallback (caso ngOnChanges não dispare)
        const updateData = event.detail;
        const currentSession = this.session();
        if (currentSession) {
          const newPhases = (updateData.phases && updateData.phases.length > 0) ? updateData.phases :
            (updateData.actions && updateData.actions.length > 0) ? updateData.actions :
              currentSession.phases;

          const newCurrentAction = updateData.currentAction !== undefined ? updateData.currentAction :
            updateData.currentIndex !== undefined ? updateData.currentIndex :
              currentSession.currentAction;

          const newCurrentPlayer = updateData.currentPlayer !== undefined ? updateData.currentPlayer : currentSession.currentPlayer;
          // ✅ CRÍTICO: Timer DEVE vir no draft_updated para resetar
          // Prioridade: updateData.timeRemaining > event.detail.timeRemaining > current timer
          const newTimeRemaining = updateData.timeRemaining !== undefined ?
            updateData.timeRemaining :
            (event.detail?.timeRemaining !== undefined ?
              event.detail.timeRemaining :
              this.timeRemaining());

          console.log('🔄 [draftUpdate] Valores extraídos:', {
            newPhases: newPhases?.length || 0,
            newCurrentAction,
            newCurrentPlayer,
            newTimeRemaining,
            timeRemainingFromUpdateData: updateData.timeRemaining,
            timeRemainingFromEvent: event.detail?.timeRemaining
          });

          console.log('🔄 [draftUpdate] Atualizando session:', {
            oldPhases: currentSession.phases?.length || 0,
            newPhases: newPhases?.length || 0,
            oldCurrentAction: currentSession.currentAction,
            newCurrentAction: newCurrentAction,
            oldCurrentPlayer: currentSession.currentPlayer,
            newCurrentPlayer: newCurrentPlayer,
            oldTimeRemaining: this.timeRemaining(),
            newTimeRemaining: newTimeRemaining
          });

          // ✅ SIGNALS: Criar novo objeto session para garantir detecção de mudança
          const updatedSession = {
            ...currentSession,
            phases: newPhases,
            actions: newPhases,
            currentAction: newCurrentAction,
            currentIndex: newCurrentAction,
            currentPlayer: newCurrentPlayer,
            // ✅ CRÍTICO: Usar teams do evento se disponível, senão preservar o existente
            teams: updateData.teams ? {
              blue: updateData.teams.blue ? {
                ...updateData.teams.blue,
                players: updateData.teams.blue.players ? [...updateData.teams.blue.players] : [],
                allBans: updateData.teams.blue.allBans ? [...updateData.teams.blue.allBans] : [],
                allPicks: updateData.teams.blue.allPicks ? [...updateData.teams.blue.allPicks] : []
              } : currentSession?.teams?.blue,
              red: updateData.teams.red ? {
                ...updateData.teams.red,
                players: updateData.teams.red.players ? [...updateData.teams.red.players] : [],
                allBans: updateData.teams.red.allBans ? [...updateData.teams.red.allBans] : [],
                allPicks: updateData.teams.red.allPicks ? [...updateData.teams.red.allPicks] : []
              } : currentSession?.teams?.red
            } : currentSession?.teams,
            // ✅ CRÍTICO: Incluir timeRemaining no session para sincronização
            timeRemaining: newTimeRemaining
          };

          // ✅ SIGNALS: Aplicar mudanças
          this.session.set(updatedSession);

          // ✅ CRÍTICO: Atualizar timer signal também
          this.timeRemaining.set(newTimeRemaining);

          // ✅ LOG DEBUG: Verificar se teams foi incluído
          console.log('🔍 [draftUpdate] teams após atualização:', {
            hasTeams: !!updatedSession.teams,
            fromEvent: !!updateData.teams,
            fromSession: !!currentSession?.teams,
            timeRemaining: updatedSession.timeRemaining
          });

          console.log(`⏰ [draftUpdate] Timer recebido e resetado: ${newTimeRemaining}s (anterior: ${this.timeRemaining()})`);

          // #region agent log
          fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:801', message: 'draftUpdate: antes de resetar timer', data: { newTimeRemaining, oldTimeRemaining: this.timeRemaining(), currentAction: newCurrentAction }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'C' }) }).catch(() => { });
          // #endregion

          // ✅ CRÍTICO: Resetar timer SEMPRE quando draft_updated é recebido
          // Isso garante que o timer seja resetado após cada ação
          this.timeRemaining.set(newTimeRemaining);
          this.cdr.markForCheck();

          // #region agent log
          fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:808', message: 'draftUpdate: após resetar timer', data: { timeRemaining: this.timeRemaining(), currentAction: newCurrentAction }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'C' }) }).catch(() => { });
          // #endregion

          console.log(`✅ [draftUpdate] Timer resetado para ${newTimeRemaining}s após ação ${newCurrentAction}`);

          // ✅ Atualizar estado do draft
          this.updateDraftState();

          // ✅ CRÍTICO: Forçar detecção de mudanças SEMPRE (OnPush requer)
          this.cdr.markForCheck();
        } else {
          console.warn('⚠️ [draftUpdate] session é null!');
        }
      } else {
        console.warn('⚠️ [draftUpdate] MatchId não bate!', {
          eventMatchId: event.detail?.matchId,
          componentMatchId: this.matchId
        });
      }
    });

    // ✅ NOVO: Listener para draft_action (principal evento do backend)
    document.addEventListener('draft_action', (event: any) => {
      if (event.detail?.matchId === this.matchId) {
        logDraft('🎯 [DraftPickBan] draft_action recebido via WebSocket:', event.detail);
        saveLogToRoot(`🚀 [WebSocket] draft_action recebido - dados atualizados via ngOnChanges`);
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (dados chegam via draft_updated)
        this.cdr.markForCheck();
      }
    });

    // ✅ NOVO: Listener para ações de draft específicas (mais granular)
    document.addEventListener('draftActionCompleted', (event: any) => {
      if (event.detail?.matchId === this.matchId) {
        logDraft('🎯 [DraftPickBan] draftActionCompleted recebido via WebSocket:', event.detail);
        saveLogToRoot(`🚀 [WebSocket] draftActionCompleted recebido - dados atualizados via ngOnChanges`);
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (dados chegam via draft_updated)
        this.cdr.markForCheck();
      }
    });

    // ✅ NOVO: Listener para mudanças de fase
    document.addEventListener('draftPhaseChanged', (event: any) => {
      if (event.detail?.matchId === this.matchId) {
        logDraft('🔄 [DraftPickBan] draftPhaseChanged recebido via WebSocket:', event.detail);
        saveLogToRoot(`🚀 [WebSocket] draftPhaseChanged recebido - dados atualizados via ngOnChanges`);
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (dados chegam via draft_updated)
        this.cdr.markForCheck();
      }
    });

    // ✅ CRÍTICO: Listener para confirmações do draft via Observable (igual draft_updated)
    this.subscriptions.push(
      this.electronEvents.draftConfirmationUpdate$.subscribe((data: any) => {
        // ✅ SIGNALS: Obter matchId atual
        const currentMatchId = this.matchId();
        if (data && data.matchId === currentMatchId) {
          console.log('📊📊📊 [draftConfirmationUpdate$] PROGRESSO RECEBIDO via ElectronEventsService!', {
            matchId: data.matchId,
            confirmedCount: data.confirmedCount,
            totalPlayers: data.totalPlayers,
            allConfirmed: data.allConfirmed
          });

          // ✅ SIGNALS: Criar NOVA referência de objeto para disparar ngOnChanges no modal (OnPush)
          this.confirmationData.set({
            confirmations: [...(data.confirmations || [])], // ✅ Nova referência de array
            confirmedCount: data.confirmedCount || 0,
            totalPlayers: data.totalPlayers || 10,
            allConfirmed: data.allConfirmed || false
          });

          console.log('📊 [draftConfirmationUpdate$] Progresso atualizado:', this.confirmationData());
          console.log('📊 [draftConfirmationUpdate$] Nova referência criada para OnPush detection');

          // ✅ Se todos confirmaram, apenas aguardar game_started (não fechar modal ainda)
          if (data.allConfirmed) {
            console.log('✅ [draftConfirmationUpdate$] TODOS OS JOGADORES CONFIRMARAM - Aguardando game_started...');
          }

          // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
          this.cdr.markForCheck();
        }
      })
    );

    // ✅ CRÍTICO: Listener para quando o jogo inicia (transição para game in progress)
    this.subscriptions.push(
      this.electronEvents.gameStarted$.subscribe((data: any) => {
        // ✅ SIGNALS: Obter matchId e session atuais
        const currentMatchId = this.matchId();
        if (data && data.matchId === currentMatchId) {
          console.log('🎮🎮🎮 [gameStarted$] EVENTO RECEBIDO via ElectronEventsService!', {
            matchId: data.matchId,
            hasGameData: !!data.gameData,
            status: data.status
          });

          logDraft('🎮 [gameStarted$] Jogo iniciado - transicionando para in_progress');
          saveLogToRoot(`🎮 [WebSocket] Jogo iniciado - transicionando para in_progress`);

          // ✅ CORREÇÃO: Limpar completamente o áudio quando o jogo inicia
          this.clearGlobalDraftAudio();

          // ✅ SIGNALS: Fechar modal de confirmação
          this.showConfirmationModal.set(false);

          // ✅ SIGNALS: Emitir evento de conclusão com gameData completo
          this.onPickBanComplete.emit({
            matchData: this.matchData(),
            session: this.session(),
            gameData: data.gameData || data, // ✅ gameData com teams + champions
            status: 'in_progress'
          });

          // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
          this.cdr.markForCheck();
        }
      })
    );

    // ✅ CRÍTICO: Garantir que o áudio do draft seja limpo também quando o draft for cancelado
    this.subscriptions.push(
      this.electronEvents.draftCancelled$.subscribe((data: any) => {
        if (!data || data.matchId === this.matchId) {
          console.log('🔇 [DraftPickBan] draftCancelled recebido - limpando áudio do draft');
          this.clearGlobalDraftAudio();
          this.cdr.markForCheck();
        }
      })
    );

    // ✅ CRÍTICO: Também limpar áudio se a partida for cancelada ou o jogo for cancelado
    this.subscriptions.push(
      this.electronEvents.matchCancelled$.subscribe((data: any) => {
        if (!data || data.matchId === this.matchId) {
          console.log('🔇 [DraftPickBan] matchCancelled recebido - limpando áudio do draft');
          this.clearGlobalDraftAudio();
          this.cdr.markForCheck();
        }
      })
    );

    this.subscriptions.push(
      this.electronEvents.gameCancelled$.subscribe((data: any) => {
        if (!data || data.matchId === this.matchId) {
          console.log('🔇 [DraftPickBan] gameCancelled recebido - limpando áudio do draft');
          this.clearGlobalDraftAudio();
          this.cdr.markForCheck();
        }
      })
    );

    // ✅ NOVO: Listener para alterações de pick
    document.addEventListener('draft_pick_changed', (event: any) => {
      if (event.detail?.matchId === this.matchId) {
        logDraft('🔄 [DraftPickBan] draft_pick_changed recebido via WebSocket:', event.detail);
        saveLogToRoot(`🔄 [WebSocket] Pick alterado - aguardando ngOnChanges`);
        // ✅ CRÍTICO: NÃO sincronizar - dados já estão atualizados via WebSocket
        // this.syncSessionWithBackend();
      }
    });
  }

  // ❌ REMOVIDO: Restore from localStorage
  // Backend (Redis/MySQL) é a fonte ÚNICA da verdade via WebSocket
  private tryRestoreFromBackup(): void {
    if (!this.matchId) {
      saveLogToRoot(`ℹ️ [tryRestoreFromBackup] matchId não disponível`);
      return;
    }

    // ✅ NOVO: Buscar SEMPRE do backend via WebSocket
    // Backend retorna dados corretos do Redis (com fallback MySQL)
    saveLogToRoot(`✅ [Draft] Dados serão recebidos do backend via WebSocket (Redis/MySQL)`);
  }

  // ✅ MELHORADO: Inicialização da sessão com logs detalhados
  private initializeSessionFromMatchData(): void {
    if (!this.matchData) {
      saveLogToRoot(`❌ [initializeSessionFromMatchData] matchData não disponível`);
      return;
    }

    logDraft('🚀 [DraftPickBan] Inicializando sessão com dados do matchData');
    saveLogToRoot(`🚀 [initializeSessionFromMatchData] Inicializando sessão`);

    // ✅ SIGNALS: Obter valor atual de matchData
    const currentMatchData = this.matchData();

    // ✅ Extrair phases/actions com verificação
    const phases = (currentMatchData.phases && currentMatchData.phases.length > 0) ? currentMatchData.phases :
      (currentMatchData.actions && currentMatchData.actions.length > 0) ? currentMatchData.actions : [];

    const currentAction = currentMatchData.currentAction !== undefined ? currentMatchData.currentAction :
      currentMatchData.currentIndex !== undefined ? currentMatchData.currentIndex : 0;

    console.log('🎯 [initializeSessionFromMatchData] Dados recebidos:', {
      hasPhases: !!currentMatchData.phases,
      phasesLength: currentMatchData.phases?.length,
      hasActions: !!currentMatchData.actions,
      actionsLength: currentMatchData.actions?.length,
      extractedPhasesLength: phases.length,
      currentAction: currentAction,
      currentPlayer: currentMatchData.currentPlayer  // ✅ Log do currentPlayer
    });

    saveLogToRoot(`🎯 [initializeSessionFromMatchData] phases=${phases.length}, currentAction=${currentAction}, currentPlayer=${currentMatchData.currentPlayer}, matchData.phases=${currentMatchData.phases?.length}, matchData.actions=${currentMatchData.actions?.length}`);

    // ✅ SIGNALS: Criar nova sessão com dados do matchData e atualizar o signal
    this.session.set({
      id: currentMatchData.matchId || 0,
      blueTeam: (currentMatchData.blueTeam || currentMatchData.team1 || []).map((p: any) => ({
        ...p,
        summonerName: p.summonerName || p.name,
        teamIndex: 1
      })),
      redTeam: (currentMatchData.redTeam || currentMatchData.team2 || []).map((p: any) => ({
        ...p,
        summonerName: p.summonerName || p.name,
        teamIndex: 2
      })),
      phases: phases,
      currentAction: currentAction,
      currentPlayer: currentMatchData.currentPlayer,  // ✅ CRÍTICO: Incluir jogador da vez
      currentPlayerIndex: 0,
      extendedTime: 0,
      phase: currentMatchData.phase || 'bans',
      // ✅ CRÍTICO: Incluir estrutura teams se vier do backend
      teams: currentMatchData.teams
    });

    // ✅ SIGNALS: Obter a sessão recém-criada para logging
    const newSession = this.session();

    const sessionInfo = {
      blueTeamCount: newSession?.blueTeam?.length || 0,
      redTeamCount: newSession?.redTeam?.length || 0,
      phasesCount: newSession?.phases?.length || 0,
      currentAction: newSession?.currentAction || 0,
      phases: newSession?.phases || []
    };

    logDraft('🚀 [DraftPickBan] Sessão inicializada:', sessionInfo);
    saveLogToRoot(`🚀 [initializeSessionFromMatchData] Sessão inicializada: ${JSON.stringify(sessionInfo)}`);

    // ✅ NOVO: Atualizar estado imediatamente após inicialização
    this.updateDraftState();
  }

  // ✅ CARREGAMENTO DE CAMPEÕES
  private async loadChampions() {
    try {
      logDraft('🔄 [loadChampions] Carregando campeões...');
      this.championService.preloadChampions().subscribe({
        next: (loaded: boolean) => {
          if (loaded) {
            // ✅ SIGNALS: Usar .set() para atualizar signals
            this.champions.set([]); // TODO: Implementar getAllChampions se necessário
            this.championsLoaded.set(true);
            logDraft(`✅ [loadChampions] Champions data loaded`);
            this.organizeChampionsByRole();
          }
        },
        error: (error: any) => {
          logDraft('❌ [loadChampions] Erro ao carregar campeões:', error);
        }
      });
    } catch (error) {
      logDraft('❌ [loadChampions] Erro ao carregar campeões:', error);
    }
  }

  private organizeChampionsByRole() {
    // ✅ SIGNALS: Usar .set() para atualizar signals
    this.championsByRole.set({}); // Temporário
    /*
    this.championService.getChampionsByRole().subscribe({
      next: (championsByRole) => {
        this.championsByRole.set(championsByRole);
      },
      error: (error) => {
        logDraft('❌ [organizeChampionsByRole] Erro ao organizar campeões por role:', error);
      }
    });
    */
  }

  // ✅ SINCRONIZAÇÃO OTIMIZADA - 100% via WebSocket + ngOnChanges
  private startSessionSync(): void {
    logDraft('[startSessionSync] 🔄 Modo 100% reativo ativado');
    saveLogToRoot('[startSessionSync] ✅ Confiando 100% em WebSocket + ngOnChanges (sem polling HTTP)');

    // ✅ CRÍTICO: DESABILITADO - ngOnChanges já recebe os dados quando draftData muda
    // this.syncSessionWithBackend();

    // ✅ CRÍTICO: DESABILITADO - Polling HTTP estava causando conflitos com WebSocket
    // this.realTimeSyncTimer = window.setInterval(...);

    logDraft('[startSessionSync] ✅ Modo reativo configurado - aguardando ngOnChanges');
  }

  private stopSessionSync(): void {
    // ✅ SIGNALS: Obter valor atual do timer
    const currentTimer = this.realTimeSyncTimer();
    if (currentTimer) {
      clearInterval(currentTimer);
      // ✅ SIGNALS: Usar .set() para atualizar signal
      this.realTimeSyncTimer.set(null);
      logDraft('[stopSessionSync] ⏹️ Sincronização periódica parada');
    }
  }

  private validateSyncConditions(): { isValid: boolean; effectiveMatchId?: string } {
    // ✅ SIGNALS: Obter valores atuais dos signals
    const currentMatchId = this.matchId();
    const currentMatchData = this.matchData();
    const currentPlayerName = this.currentPlayer();

    const effectiveMatchId = currentMatchId || currentMatchData?.matchId || currentMatchData?.id;
    if (!effectiveMatchId || !currentPlayerName) {
      saveLogToRoot(`❌ [syncSessionWithBackend] matchId ou currentPlayer não disponível: matchId=${effectiveMatchId}, currentPlayer=${!!currentPlayerName}`);
      logDraft('[syncSessionWithBackend] ❌ matchId ou currentPlayer não disponível');
      return { isValid: false };
    }

    // ✅ SIGNALS: Update matchId if necessary
    if (effectiveMatchId !== currentMatchId) {
      this.matchId.set(effectiveMatchId);
      saveLogToRoot(`🔄 [syncSessionWithBackend] matchId corrigido: ${effectiveMatchId}`);
    }

    return { isValid: true, effectiveMatchId };
  }

  private mergeSessionData(response: any): void {
    const backendCurrentAction = response.session.currentAction;
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    const currentCurrentAction = currentSession?.currentAction || 0;

    console.log('🔍 [mergeSessionData] === DADOS RECEBIDOS ===', {
      hasTeams: !!response.session.teams,
      teamsBlue: !!response.session.teams?.blue,
      teamsRed: !!response.session.teams?.red,
      currentAction: backendCurrentAction
    });

    logDraft(`🔄 [mergeSessionData] === INICIANDO MERGE ===`);
    logDraft(`🔄 [mergeSessionData] currentAction: ${currentCurrentAction} → ${backendCurrentAction}`);
    logDraft(`🔄 [mergeSessionData] teams presente: ${!!response.session.teams}`);
    saveLogToRoot(`🔄 [mergeSessionData] currentAction: ${currentCurrentAction} → ${backendCurrentAction}`);

    if (backendCurrentAction === undefined || backendCurrentAction < 0) {
      logDraft(`❌ [mergeSessionData] backendCurrentAction inválido: ${backendCurrentAction}`);
      saveLogToRoot(`❌ [mergeSessionData] backendCurrentAction inválido: ${backendCurrentAction}`);
      return;
    }

    const currentActions = currentSession?.actions || [];
    const backendActions = response.session.actions || [];

    // ✅ CORREÇÃO: Sempre usar dados do backend como fonte de verdade
    // Isso resolve o problema de atualização atrasada
    const actionsToUse = backendActions;

    // ✅ CORREÇÃO: Log detalhado da sincronização de ações
    if (backendActions.length !== currentActions.length) {
      saveLogToRoot(`🔄 [mergeSessionData] Ações diferentes: current=${currentActions.length}, backend=${backendActions.length}`);
      const actionSummary = backendActions.map((action: any) => `${action.playerName}→${action.champion?.name}`);
      saveLogToRoot(`🔄 [mergeSessionData] Backend actions: ${JSON.stringify(actionSummary)}`);
    }

    // ✅ NOVO: Log antes da atualização
    const oldSession = { ...currentSession };

    // ✅ SIGNALS: Criar NOVA referência de objeto para session (OnPush)
    this.session.set({
      ...currentSession,
      // ✅ SEMPRE usar dados do backend
      actions: actionsToUse,
      team1Picks: response.session.team1Picks || [],
      team1Bans: response.session.team1Bans || [],
      team2Picks: response.session.team2Picks || [],
      team2Bans: response.session.team2Bans || [],
      currentAction: backendCurrentAction,
      phase: response.session.phase || 'bans',
      // ✅ CORREÇÃO: Usar teams do backend para garantir consistência
      blueTeam: response.session.blueTeam || response.session.team1 || currentSession?.blueTeam || [],
      redTeam: response.session.redTeam || response.session.team2 || currentSession?.redTeam || [],
      phases: response.session.phases || currentSession?.phases || [],
      // ✅ CRÍTICO: Incluir estrutura teams que vem do backend!
      teams: response.session.teams || currentSession?.teams
    });

    // ✅ SIGNALS: Extrair dados de confirmação e usar .set()
    this.confirmationData.set(response.session.confirmations ? {
      confirmations: response.session.confirmations,
      allConfirmed: response.session.allConfirmed || false
    } : null);

    logDraft(`✅ [mergeSessionData] Dados de confirmação extraídos:`, this.confirmationData());

    // ✅ SIGNALS: Obter nova sessão para logging
    const newSession = this.session();

    // ✅ NOVO: Log após a atualização
    console.log('✅ [mergeSessionData] === APÓS MERGE ===', {
      sessionHasTeams: !!newSession.teams,
      sessionTeamsBlue: !!newSession.teams?.blue,
      sessionTeamsRed: !!newSession.teams?.red,
      currentAction: newSession.currentAction
    });

    logDraft(`✅ [mergeSessionData] Merge concluído - currentAction atualizado: ${oldSession.currentAction} → ${newSession.currentAction}`);
    logDraft(`✅ [mergeSessionData] teams recebido do backend:`, response.session.teams ? 'PRESENTE' : 'AUSENTE');
    if (response.session.teams) {
      logDraft(`✅ [mergeSessionData] teams.blue:`, response.session.teams.blue ? 'OK' : 'MISSING');
      logDraft(`✅ [mergeSessionData] teams.red:`, response.session.teams.red ? 'OK' : 'MISSING');
    }
    logDraft(`✅ [mergeSessionData] teams na session após merge:`, newSession.teams ? 'PRESENTE' : 'AUSENTE');
    saveLogToRoot(`✅ [mergeSessionData] Ações atualizadas: ${actionsToUse.length}, currentAction: ${backendCurrentAction}`);
    saveLogToRoot(`🔄 [mergeSessionData] Session.currentAction agora é: ${newSession.currentAction}`);
    saveLogToRoot(`🔄 [mergeSessionData] Session.teams presente: ${!!newSession.teams}`);

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush após atualizar session
    this.cdr.markForCheck();
  }

  private async syncSessionWithBackend(): Promise<void> {
    const validation = this.validateSyncConditions();
    if (!validation.isValid) return;

    try {
      const url = `${this.baseUrl}/match/${validation.effectiveMatchId}/draft-session`;
      logDraft(`🔄 [syncSessionWithBackend] === INICIANDO SINCRONIZAÇÃO ===`);
      logDraft(`🔄 [syncSessionWithBackend] URL: ${url}`);
      saveLogToRoot(`🔄 [syncSessionWithBackend] Sincronizando com: ${url}`);

      const response: any = await firstValueFrom(this.http.get(url, {
        headers: this.apiService.getAuthenticatedHeaders()
      }));

      // ✅ CORREÇÃO: Backend retorna dados diretamente (sem wrapper "session")
      if (!response || response.exists === false) {
        logDraft('[syncSessionWithBackend] ❌ Resposta inválida do backend ou draft não existe');
        return;
      }

      // ✅ SIGNALS: Capturar session atual para comparação
      const currentSession = this.session();

      const oldCurrentAction = currentSession?.currentAction || 0;
      // ✅ Aceitar currentAction OU currentIndex (backend envia currentIndex)
      const newCurrentAction = response.currentAction !== undefined ? response.currentAction : response.currentIndex || 0;
      const oldPhasesCount = currentSession?.phases?.length || 0;
      // ✅ Aceitar phases OU actions (backend envia actions)
      const newPhasesCount = (response.phases || response.actions)?.length || 0;

      logDraft(`🔄 [syncSessionWithBackend] Comparando: old=${oldCurrentAction}, new=${newCurrentAction}`);
      saveLogToRoot(`🔄 [syncSessionWithBackend] Resposta recebida: oldCurrentAction=${oldCurrentAction}, newCurrentAction=${newCurrentAction}, oldPhases=${oldPhasesCount}, newPhases=${newPhasesCount}`);
      saveLogToRoot(`🔄 [syncSessionWithBackend] Resposta completa: ${JSON.stringify(response)}`);

      // ✅ Passar resposta direta (não response.session)
      this.mergeSessionData({ session: response });

      // ✅ SIGNALS: CORREÇÃO - SEMPRE atualizar na primeira sincronização ou quando há mudanças
      const isFirstSync = !currentSession || currentSession.currentAction === undefined;
      const hasChanges = oldCurrentAction !== newCurrentAction || oldPhasesCount !== newPhasesCount;

      if (isFirstSync || hasChanges) {
        logDraft(`✅ [syncSessionWithBackend] ${isFirstSync ? 'Primeira sincronização' : 'Mudanças detectadas'} (${oldCurrentAction}→${newCurrentAction}) - atualizando interface`);
        saveLogToRoot(`✅ [syncSessionWithBackend] ${isFirstSync ? 'Primeira sincronização' : 'Mudanças detectadas'} - atualizando interface`);
        this.updateDraftState();
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateDraftState já chama markForCheck)
        this.cdr.markForCheck();
      } else {
        logDraft(`⏭️ [syncSessionWithBackend] Sem mudanças (${oldCurrentAction}→${newCurrentAction}) - ignorando atualização`);
        saveLogToRoot(`⏭️ [syncSessionWithBackend] Sem mudanças - ignorando atualização`);
        // ✅ CORREÇÃO: Mesmo sem mudanças, garantir que o estado está correto na interface
        this.updateDraftState();
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
        this.cdr.markForCheck();
      }

      logDraft('[syncSessionWithBackend] ✅ Interface atualizada após sincronização');
      saveLogToRoot(`✅ [syncSessionWithBackend] Interface atualizada após sincronização`);
    } catch (error: any) {
      // ✅ TRATAMENTO ESPECÍFICO: backend pythonic não expõe /draft-session (404 é esperado)
      const status = error?.status ?? error?.statusCode;
      if (status === 404) {
        logDraft('[syncSessionWithBackend] ⚠️ Endpoint /draft-session não existe no backend atual (404) - ignorando sem retry');
        saveLogToRoot(`⚠️ [syncSessionWithBackend] /draft-session não disponível (404) - usando apenas eventos em tempo real`);
        return;
      }

      logDraft('[syncSessionWithBackend] ❌ Erro ao sincronizar com backend:', error);
      saveLogToRoot(`❌ [syncSessionWithBackend] Erro: ${error}`);
    }
  }

  // ✅ NOVO: Sincronização imediata com retry automático
  private async syncSessionWithRetry(maxRetries: number = 3, retryDelay: number = 500): Promise<void> {
    logDraft(`🔄 [syncSessionWithRetry] Iniciando sincronização imediata (max retries: ${maxRetries})`);
    saveLogToRoot(`🔄 [syncSessionWithRetry] Iniciando sincronização imediata após ação`);

    for (let attempt = 1; attempt <= maxRetries; attempt++) {
      try {
        const validation = this.validateSyncConditions();
        if (!validation.isValid) {
          logDraft(`❌ [syncSessionWithRetry] Tentativa ${attempt}: Condições de sync inválidas`);
          return;
        }

        const url = `${this.baseUrl}/match/${validation.effectiveMatchId}/draft-session`;
        const response: any = await firstValueFrom(this.http.get(url, {
          headers: this.apiService.getAuthenticatedHeaders()
        }));

        // ✅ CORREÇÃO: Backend retorna dados diretamente (sem wrapper)
        if (response && response.exists !== false) {
          logDraft(`✅ [syncSessionWithRetry] Tentativa ${attempt}: Sucesso`);
          saveLogToRoot(`✅ [syncSessionWithRetry] Sincronização imediata bem-sucedida na tentativa ${attempt}`);

          // ✅ Passar resposta direta (não response.session)
          this.mergeSessionData({ session: response });
          this.updateDraftState();
          // ✅ CRÍTICO: mergeSessionData e updateDraftState já chamam markForCheck
          return; // Sucesso, sair do loop
        } else {
          throw new Error('Resposta inválida do backend');
        }
      } catch (error: any) {
        // ✅ TRATAMENTO ESPECÍFICO: backend pythonic não expõe /draft-session (404 é esperado)
        const status = error?.status ?? error?.statusCode;
        if (status === 404) {
          logDraft(`⚠️ [syncSessionWithRetry] /draft-session retornou 404 - desativando retries para backend atual`);
          saveLogToRoot(`⚠️ [syncSessionWithRetry] /draft-session não existe (404) - usando apenas fluxo WebSocket`);
          return;
        }

        logDraft(`❌ [syncSessionWithRetry] Tentativa ${attempt} falhou:`, error);
        saveLogToRoot(`❌ [syncSessionWithRetry] Tentativa ${attempt} falhou: ${JSON.stringify(error)}`);

        if (attempt < maxRetries) {
          logDraft(`⏳ [syncSessionWithRetry] Aguardando ${retryDelay}ms antes da próxima tentativa`);
          await new Promise(resolve => setTimeout(resolve, retryDelay));
          retryDelay *= 1.5; // Aumentar o delay exponencialmente
        } else {
          logDraft(`❌ [syncSessionWithRetry] Todas as ${maxRetries} tentativas falharam`);
          saveLogToRoot(`❌ [syncSessionWithRetry] Falha após ${maxRetries} tentativas`);
        }
      }
    }
  }

  // ✅ MELHORADO: Atualização de estado com logs detalhados e controle de concorrência
  private updateDraftState(): void {
    if (!this.session) {
      saveLogToRoot(`❌ [updateDraftState] Session não existe`);
      logDraft('🔄 [updateDraftState] ❌ Session não existe');
      return;
    }

    if (this.updateInProgress) {
      saveLogToRoot(`⚠️ [updateDraftState] Update já em progresso - ignorando`);
      return;
    }

    this.updateInProgress = true;

    try {
      logDraft('🔄 [updateDraftState] === INICIANDO ATUALIZAÇÃO DE ESTADO ===');

      // ✅ SIGNALS: Obter valores atuais dos signals
      const currentSession = this.session();
      const currentIsEditingMode = this.isEditingMode();

      saveLogToRoot(`🔄 [updateDraftState] Iniciando atualização de estado. currentAction=${currentSession.currentAction}, phases.length=${currentSession.phases?.length || 0}, isEditingMode=${currentIsEditingMode}`);

      // ✅ CRÍTICO: Se estamos em modo de edição, NÃO fazer atualizações que alterem a interface
      if (currentIsEditingMode) {
        logDraft('🎯 [updateDraftState] MODO EDIÇÃO ATIVO - saltando atualizações da interface');
        saveLogToRoot(`🎯 [updateDraftState] MODO EDIÇÃO ATIVO - preservando estado dos modais`);
        return;
      }

      // ✅ CORREÇÃO: Verificar se currentAction é válido
      if (currentSession.currentAction === undefined || currentSession.currentAction === null) {
        saveLogToRoot(`⚠️ [updateDraftState] currentAction undefined/null (${currentSession.currentAction}), aguardando ngOnChanges...`);
        logDraft('⚠️ [updateDraftState] currentAction undefined/null, aguardando ngOnChanges...');
        // ✅ CRÍTICO: NÃO forçar sync HTTP - aguardar WebSocket + ngOnChanges
        // this.syncSessionWithBackend();
        return;
      }

      // ✅ CORREÇÃO: Verificar se draft foi completado ANTES de considerar currentAction inválido
      if (currentSession.currentAction >= currentSession.phases.length) {
        const isDraftCompleted = currentSession.phase === 'completed' ||
          currentSession.currentAction >= currentSession.phases.length;

        if (isDraftCompleted) {
          logDraft('🎯 [updateDraftState] Draft completado detectado - exibindo modal de confirmação');
          saveLogToRoot(`✅ [updateDraftState] Draft completado (currentAction=${currentSession.currentAction}, phases=${currentSession.phases.length})`);

          // ✅ LOGS DETALHADOS: Investigar dados da sessão para o modal
          console.log('🔍 [Modal Confirmação] Dados da sessão:', {
            currentAction: currentSession.currentAction,
            phase: currentSession.phase,
            phasesCount: currentSession.phases?.length,
            phasesWithanys: currentSession.phases?.filter((phase: any) => phase.champion)?.length || 0,
            blueTeamLength: currentSession.blueTeam?.length || 0,
            redTeamLength: currentSession.redTeam?.length || 0,
            confirmationData: this.confirmationData()
          });

          // Log detalhado das fases
          currentSession.phases?.forEach((phase: any, index: number) => {
            console.log(`🔍 [Modal Confirmação] Fase ${index}:`, {
              action: phase.action,
              team: phase.team,
              playerId: phase.playerId,
              playerName: phase.playerName,
              hasany: !!phase.champion,
              championName: phase.champion?.name || 'N/A'
            });
          });

          // ✅ CORREÇÃO: Limpar completamente o áudio quando draft completa
          this.clearGlobalDraftAudio();

          // ✅ SIGNALS: Atualizar estado da interface para mostrar modal de confirmação
          this.isMyTurn.set(false);
          this.showChampionModal.set(false);
          this.showConfirmationModal.set(true);
          // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
          this.cdr.markForCheck();
          return;
        }

        saveLogToRoot(`⚠️ [updateDraftState] currentAction inválido (${currentSession.currentAction}), aguardando ngOnChanges...`);
        logDraft('⚠️ [updateDraftState] currentAction inválido, aguardando ngOnChanges...');
        // ✅ CRÍTICO: NÃO forçar sync HTTP - aguardar WebSocket + ngOnChanges
        // this.syncSessionWithBackend();
        return;
      }

      // ✅ SIGNALS: Obter valores atuais
      const currentMatchId = this.matchId();
      const currentMatchData = this.matchData();

      // ✅ CORREÇÃO: Verificar se matchId está disponível
      if (!currentMatchId) {
        saveLogToRoot(`⚠️ [updateDraftState] matchId não disponível, tentando corrigir`);
        const effectiveMatchId = currentMatchData?.matchId || currentMatchData?.id;
        if (effectiveMatchId) {
          // ✅ SIGNALS: Usar .set() para atualizar matchId
          this.matchId.set(effectiveMatchId);
          saveLogToRoot(`✅ [updateDraftState] matchId corrigido: ${effectiveMatchId}`);
        } else {
          saveLogToRoot(`❌ [updateDraftState] Não foi possível corrigir matchId`);
          return;
        }
      }

      const currentPhase = currentSession.phases[currentSession.currentAction];
      if (!currentPhase) {
        saveLogToRoot(`❌ [updateDraftState] Fase atual não existe para currentAction=${currentSession.currentAction}`);
        logDraft('🔄 [updateDraftState] ❌ Fase atual não existe para currentAction:', currentSession.currentAction);
        return;
      }

      // ✅ SIGNALS: Atualizar jogador da vez com mais informações
      this.currentPlayerTurn.set({
        playerId: currentPhase.byPlayer, // ✅ CORREÇÃO: byPlayer ao invés de playerId
        playerName: currentPhase.byPlayer, // ✅ CORREÇÃO: byPlayer contém o nome
        team: currentPhase.team,
        action: currentPhase.type, // ✅ CRÍTICO: type ao invés de action (estrutura do backend)
        actionIndex: currentPhase.index, // ✅ CORREÇÃO: index ao invés de actionIndex
        playerIndex: currentPhase.index // ✅ CORREÇÃO: index serve como playerIndex também
      });

      saveLogToRoot(`🔄 [updateDraftState] CurrentPlayerTurn definido: ${JSON.stringify(this.currentPlayerTurn())}`);

      // ✅ MELHORADO: Verificar se é a vez do jogador atual
      const myTurn = this.checkIfMyTurn();
      this.isMyTurn.set(myTurn);

      saveLogToRoot(`🔄 [updateDraftState] isMyTurn=${myTurn}`);

      // ✅ MELHORADO: Atualizar estado da interface (apenas se não estiver em modo de edição)
      // ✅ CRÍTICO: NÃO chamar updateInterfaceState durante modo de edição
      const isEditingNow = this.isEditingMode();
      if (!isEditingNow) {
        this.updateInterfaceState();
      } else {
        saveLogToRoot(`⏭️ [updateDraftState] Modo de edição ativo - PULANDO updateInterfaceState`);
      }

      // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateInterfaceState já chama detectChanges quando necessário)
      this.cdr.markForCheck();

      logDraft('✅ [updateDraftState] Estado do draft atualizado com sucesso');
      saveLogToRoot(`✅ [updateDraftState] Estado do draft atualizado com sucesso`);
    } finally {
      this.updateInProgress = false;
    }
  }

  private updateInterfaceState(): void {
    logDraft('🔄 [updateInterfaceState] === ATUALIZANDO INTERFACE ===');

    // ✅ SIGNALS: Obter valores atuais
    const currentIsMyTurn = this.isMyTurn();
    const currentPlayerTurn = this.currentPlayerTurn();
    const currentIsEditingMode = this.isEditingMode();
    const currentSession = this.session();

    saveLogToRoot(`🔄 [updateInterfaceState] Atualizando interface. isMyTurn=${currentIsMyTurn}, currentPlayerTurn.action=${currentPlayerTurn?.action}, isEditingMode=${currentIsEditingMode}`);

    // ✅ CRÍTICO: Se está em modo de edição, NÃO alterar estados dos modais
    if (currentIsEditingMode) {
      logDraft('🔄 [updateInterfaceState] Modo de edição ativo - mantendo modal de campeão aberto');
      saveLogToRoot(`🎯 [updateInterfaceState] Modo de edição ativo - preservando estado do modal`);

      const currentShowChampionModal = this.showChampionModal();
      const currentShowConfirmationModal = this.showConfirmationModal();
      saveLogToRoot(`🔍 [updateInterfaceState] Estado preservado: showChampionModal=${currentShowChampionModal}, showConfirmationModal=${currentShowConfirmationModal}`);

      // ✅ NOVO: Garantir que o modal de campeão está aberto durante edição
      if (!currentShowChampionModal) {
        saveLogToRoot(`⚠️ [updateInterfaceState] CORREÇÃO: Modal de campeão estava fechado durante edição - reabrindo`);
        this.showChampionModal.set(true);
      }

      // ✅ NOVO: Garantir que o modal de confirmação está fechado durante edição
      if (currentShowConfirmationModal) {
        saveLogToRoot(`⚠️ [updateInterfaceState] CORREÇÃO: Modal de confirmação estava aberto durante edição - fechando`);
        this.showConfirmationModal.set(false);
      }

      saveLogToRoot(`🎯 [updateInterfaceState] Estado final modo edição: showChampionModal=${this.showChampionModal()}, showConfirmationModal=${this.showConfirmationModal()}`);
      // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
      this.cdr.markForCheck();
      return;
    }

    // ✅ NOVO: Verificar se draft foi completado
    // ✅ CRÍTICO: Modal só deve abrir quando TODOS os jogadores terminaram suas ações
    const allPhasesCompleted = currentSession.phases?.every((phase: any) => {
      // Verificar se a fase tem um campeão selecionado
      return !!(phase.championId || phase.champion?.id);
    }) || false;

    const isDraftCompleted = (currentSession.phase === 'completed' ||
      currentSession.currentAction >= (currentSession.phases?.length || 0)) &&
      allPhasesCompleted;

    if (isDraftCompleted) {
      logDraft('🎯 [updateInterfaceState] Draft completado - mostrando modal de confirmação');
      saveLogToRoot(`✅ [updateInterfaceState] Draft completado - mostrando modal de confirmação (todas as fases completas: ${allPhasesCompleted})`);
      this.showChampionModal.set(false);
      this.showConfirmationModal.set(true);
      // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
      this.cdr.markForCheck();
      return;
    }

    // ✅ MELHORADO: Verificar se deve mostrar o modal de campeões
    const actionIsPick = currentPlayerTurn?.action === 'pick';
    const actionIsBan = currentPlayerTurn?.action === 'ban';
    const actionIsValid = actionIsPick || actionIsBan;
    const hasSession = !!currentSession;
    const isBeforeEnd = currentSession && currentSession.currentAction < (currentSession.phases?.length || 0);

    const shouldShowModal = currentIsMyTurn && actionIsValid && hasSession && isBeforeEnd;

    // ✅ SIGNALS: Obter currentPlayer para debug
    const currentPlayerName = this.currentPlayer();

    // ✅ DEBUG CRÍTICO: Logs SUPER detalhados
    console.log('🔍🔍🔍 [updateInterfaceState] DEBUG COMPLETO DO MODAL:', {
      '1_isMyTurn': currentIsMyTurn,
      '2_currentPlayerTurn': currentPlayerTurn,
      '3_action': currentPlayerTurn?.action,
      '4_actionIsPick': actionIsPick,
      '5_actionIsBan': actionIsBan,
      '6_actionIsValid': actionIsValid,
      '7_hasSession': hasSession,
      '8_currentAction': currentSession?.currentAction,
      '9_phasesLength': currentSession?.phases?.length || 0,
      '10_isBeforeEnd': isBeforeEnd,
      '11_shouldShowModal': shouldShowModal,
      '12_currentPlayer_local': currentPlayerName?.summonerName || currentPlayerName?.displayName,
      '13_currentPlayer_session': currentSession?.currentPlayer
    });

    saveLogToRoot(`🔍 [updateInterfaceState] MODAL DEBUG: isMyTurn=${currentIsMyTurn}, action=${currentPlayerTurn?.action}, shouldShowModal=${shouldShowModal}`);

    if (shouldShowModal) {
      console.log('✅ [updateInterfaceState] ABRINDO MODAL DE CAMPEÕES!');
      logDraft('🔄 [updateInterfaceState] É minha vez de pick ou ban - mostrando modal');
      saveLogToRoot(`✅ [updateInterfaceState] Mostrando modal de campeões para ação: ${currentPlayerTurn?.action}`);
      this.showChampionModal.set(true);
      this.showConfirmationModal.set(false);
    } else {
      console.log('❌ [updateInterfaceState] NÃO ABRIR MODAL');
      logDraft('🔄 [updateInterfaceState] Não é minha vez ou condições não atendidas - ocultando modal');
      saveLogToRoot(`❌ [updateInterfaceState] Ocultando modal. isMyTurn=${currentIsMyTurn}, action=${currentPlayerTurn?.action}, currentAction=${currentSession?.currentAction}, phasesLength=${currentSession?.phases?.length || 0}`);
      this.showChampionModal.set(false);
    }

    // ✅ NOVO: Log detalhado do estado da interface
    const interfaceState = {
      showChampionModal: this.showChampionModal(),
      showConfirmationModal: this.showConfirmationModal(),
      isMyTurn: currentIsMyTurn,
      currentAction: currentSession?.currentAction,
      phasesLength: currentSession?.phases?.length || 0,
      currentPhaseAction: currentPlayerTurn?.action,
      shouldShowModal,
      isDraftCompleted,
      isEditingMode: currentIsEditingMode
    };

    logDraft('🔄 [updateInterfaceState] Interface atualizada:', interfaceState);
    saveLogToRoot(`🔄 [updateInterfaceState] Interface atualizada: ${JSON.stringify(interfaceState)}`);

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  // ✅ MELHORADO: Verificação de turno com logs detalhados
  private checkIfMyTurn(): boolean {
    // ✅ SIGNALS: Obter valores atuais
    const currentSession = this.session();
    const currentPlayerData = this.currentPlayer();

    if (!currentSession || !currentPlayerData) {
      saveLogToRoot(`❌ [checkIfMyTurn] Session ou currentPlayer não disponível: session=${!!currentSession}, currentPlayer=${!!currentPlayerData}`);
      return false;
    }

    const currentPhase = currentSession.phases[currentSession.currentAction];
    if (!currentPhase) {
      saveLogToRoot(`❌ [checkIfMyTurn] Fase atual não encontrada: currentAction=${currentSession.currentAction}, phases.length=${currentSession.phases?.length || 0}`);
      return false;
    }

    // ✅ MELHORADO: Múltiplas formas de identificar o jogador atual
    const currentPlayerIdentifiers = [
      currentPlayerData.puuid,
      currentPlayerData.summonerName,
      currentPlayerData.displayName,
      currentPlayerData.name,
      currentPlayerData.gameName ? `${currentPlayerData.gameName}#${currentPlayerData.tagLine}` : null
    ].filter(Boolean);

    // ✅ PRIORIDADE MÁXIMA: Usar currentPlayer do backend (enviado pelo DraftFlowService)
    const turnPlayerIdentifiers = [
      currentSession.currentPlayer,  // ✅ CRÍTICO: Backend calcula corretamente quem é o jogador da vez
      currentPhase.byPlayer, // ✅ CORREÇÃO: byPlayer ao invés de playerId/playerName
      currentPhase.byPlayer // ✅ Garantir que está no array
    ].filter(Boolean);

    // ✅ NOVO: Log detalhado para debug
    const debugInfo = {
      currentAction: currentSession.currentAction,
      currentPhaseAction: currentPhase.type, // ✅ CORREÇÃO: type ao invés de action
      currentPhaseTeam: currentPhase.team,
      currentPlayerIdentifiers,
      turnPlayerIdentifiers,
      currentPlayer: {
        puuid: currentPlayerData.puuid,
        summonerName: currentPlayerData.summonerName,
        displayName: currentPlayerData.displayName,
        name: currentPlayerData.name,
        gameName: currentPlayerData.gameName,
        tagLine: currentPlayerData.tagLine
      },
      currentPhase: {
        byPlayer: currentPhase.byPlayer, // ✅ CORREÇÃO: byPlayer ao invés de playerId
        championId: currentPhase.championId,
        type: currentPhase.type, // ✅ CORREÇÃO: type ao invés de action
        team: currentPhase.team,
        index: currentPhase.index
      }
    };

    console.warn('🚨🚨🚨 [checkIfMyTurn] DEBUG COMPLETO:', debugInfo);
    console.warn('🚨 [checkIfMyTurn] currentPlayerIdentifiers:', currentPlayerIdentifiers);
    console.warn('🚨 [checkIfMyTurn] turnPlayerIdentifiers:', turnPlayerIdentifiers);
    console.warn('🚨 [checkIfMyTurn] sessionCurrentPlayer:', currentSession.currentPlayer);
    logDraft('🔄 [checkIfMyTurn] Verificando turno:', debugInfo);
    saveLogToRoot(`🔍 [checkIfMyTurn] Debug: ${JSON.stringify(debugInfo)}`);

    // ✅ MELHORADO: Comparação mais robusta
    const isMyTurn = currentPlayerIdentifiers.some(currentId =>
      turnPlayerIdentifiers.some(turnId =>
        currentId === turnId ||
        currentId?.toLowerCase() === turnId?.toLowerCase()
      )
    );

    console.warn(`🚨🚨🚨 [checkIfMyTurn] RESULTADO: isMyTurn = ${isMyTurn}`);

    if (isMyTurn) {
      console.warn('✅✅✅ [checkIfMyTurn] É MINHA VEZ! Abrindo modal...');
      saveLogToRoot(`✅ [checkIfMyTurn] É minha vez! currentPlayerIdentifiers=${JSON.stringify(currentPlayerIdentifiers)}, turnPlayerIdentifiers=${JSON.stringify(turnPlayerIdentifiers)}`);
    } else {
      console.warn('❌❌❌ [checkIfMyTurn] NÃO É MINHA VEZ');
      saveLogToRoot(`❌ [checkIfMyTurn] Não é minha vez. currentPlayerIdentifiers=${JSON.stringify(currentPlayerIdentifiers)}, turnPlayerIdentifiers=${JSON.stringify(turnPlayerIdentifiers)}`);
    }

    return isMyTurn;
  }

  // ✅ MÉTODOS DE EXIBIÇÃO
  getBannedChampions(): any[] {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) return [];

    const bannedChampions: any[] = [];

    // ✅ Usar allBans da estrutura hierárquica (mais simples e direto)
    if (currentSession.teams) {
      // Time azul
      const blueBans = currentSession.teams.blue?.allBans || [];
      blueBans.forEach((championId: string) => {
        const champion = this.getChampionFromCache(parseInt(championId, 10));
        if (champion) {
          bannedChampions.push(champion);
        }
      });

      // Time vermelho
      const redBans = currentSession.teams.red?.allBans || [];
      redBans.forEach((championId: string) => {
        const champion = this.getChampionFromCache(parseInt(championId, 10));
        if (champion) {
          bannedChampions.push(champion);
        }
      });

      console.log(`✅ [getBannedChampions] Encontrados ${bannedChampions.length} bans:`, bannedChampions.map(c => c.name));
    }
    // FALLBACK: Estrutura antiga (phases)
    else if (currentSession.phases) {
      const bannedFromPhases = currentSession.phases
        .filter((phase: any) => phase.action === 'ban' && phase.champion && phase.locked)
        .map((phase: any) => phase.champion!)
        .filter((champion: any, index: number, self: any[]) =>
          index === self.findIndex((c: any) => c.id === champion.id)
        );
      bannedChampions.push(...bannedFromPhases);
    }

    return bannedChampions;
  }

  // ✅ NOVO: Buscar campeão do cache do ChampionService (síncrono)
  private getChampionFromCache(championId: number): any {
    const cache = (this.championService as any).championsCache as Map<string, any>;
    if (!cache) return null;

    // ✅ Tentar buscar diretamente pelo key
    let champion = cache.get(championId.toString());

    if (!champion) {
      // ✅ FALLBACK: Buscar em todos os campeões pelo ID alternativo
      // O Data Dragon tem tanto "key" quanto "id" para cada campeão
      for (const [key, champ] of cache.entries()) {
        // championId do backend pode corresponder ao "key" (número) ou precisar conversão
        if (champ.key === championId.toString() ||
          parseInt(champ.key, 10) === championId) {
          champion = champ;
          console.log(`✅ [getChampionFromCache] Campeão ${championId} encontrado via fallback: ${champ.name} (key: ${champ.key})`);
          break;
        }
      }
    } else {
      console.log(`✅ [getChampionFromCache] Campeão ${championId} encontrado: ${champion.name}`);
    }

    if (!champion) {
      console.warn(`⚠️ [getChampionFromCache] Campeão ${championId} NÃO encontrado em ${cache.size} campeões`);
      // Apenas logar as primeiras 5 entradas para debug
      let count = 0;
      for (const [key, champ] of cache.entries()) {
        if (count++ < 5) {
          console.log(`  - key: ${key}, name: ${champ.name}, championKey: ${champ.key}`);
        }
      }
    }

    return champion || null;
  }

  // ✅ NOVO: Carregar campeões no início do draft
  private loadChampionsForDraft(): void {
    // ✅ Usar getChampionById para forçar carregamento do cache
    this.championService.getChampionById(1).subscribe({
      next: () => {
        // ✅ SIGNALS: Usar .set() para atualizar signal
        this.championsLoaded.set(true);
        const cacheSize = (this.championService as any).championsCache?.size || 0;
        console.log('✅ [loadChampionsForDraft] Campeões carregados:', cacheSize);
      },
      error: (err: any) => {
        console.error('❌ [loadChampionsForDraft] Erro ao carregar campeões:', err);
      }
    });
  }

  getSortedTeamByLane(team: 'blue' | 'red'): any[] {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) {
      return [];
    }

    // ✅ PRIORIDADE 1: Usar teams.blue/red.players (estrutura hierárquica MySQL)
    let teamPlayers: any[];
    if (currentSession.teams?.[team]?.players) {
      teamPlayers = currentSession.teams[team].players;
    } else {
      // ✅ FALLBACK: Usar blueTeam/redTeam (estrutura flat - compatibilidade)
      teamPlayers = this.isBlueTeam(team) ? currentSession.blueTeam : currentSession.redTeam;
    }

    const sortedPlayers = this.sortPlayersByLane(teamPlayers);

    return sortedPlayers;
  }

  private sortPlayersByLane(players: any[]): any[] {
    const laneOrder = ['top', 'jungle', 'mid', 'bot', 'support'];  // ✅ Incluir 'bot' também
    const playersCopy = [...players];

    playersCopy.sort((a, b) => {
      // ✅ CORREÇÃO: Usar assignedLane primeiro (vem do backend), depois lane como fallback
      let laneA = a.assignedLane || a.lane || 'unknown';
      let laneB = b.assignedLane || b.lane || 'unknown';

      // ✅ Normalizar "adc" para "bot"
      if (laneA === 'adc') laneA = 'bot';
      if (laneB === 'adc') laneB = 'bot';

      const indexA = laneOrder.indexOf(laneA);
      const indexB = laneOrder.indexOf(laneB);

      if (indexA === -1 && indexB === -1) return 0;
      if (indexA === -1) return 1;
      if (indexB === -1) return -1;

      return indexA - indexB;
    });

    const sortedPlayers = playersCopy;

    return sortedPlayers;
  }

  getPlayerLaneDisplayForPlayer(player: any): string {
    const lane = player.lane || 'unknown';
    return this.getLaneDisplayName(lane);
  }

  getLaneDisplayName(lane: string): string {
    const laneNames: { [key: string]: string } = {
      'top': '🛡️ Top',
      'jungle': '🌲 Jungle',
      'mid': '⚡ Mid',
      'adc': '🏹 ADC',
      'bot': '🏹 ADC',  // ✅ CORREÇÃO: Backend envia 'bot', mapear para ADC
      'support': '💎 Support',
      'unknown': '❓ Unknown'
    };
    return laneNames[lane] || laneNames['unknown'];
  }

  isCurrentPlayer(player: any): boolean {
    // ✅ SIGNALS: Obter valor atual do currentPlayer
    const currentPlayerData = this.currentPlayer();
    if (!currentPlayerData || !player) return false;
    return this.botService.comparePlayers(currentPlayerData, player);
  }

  isCurrentPlayerForPick(team: 'blue' | 'red', pickIndex: number): boolean {
    // ✅ SIGNALS: Obter valores atuais
    const currentPlayerData = this.currentPlayer();
    const currentSession = this.session();
    if (!currentPlayerData || !currentSession) return false;

    const teamPlayers = this.isBlueTeam(team) ? currentSession.blueTeam : currentSession.redTeam;
    const player = teamPlayers.find((p: any) => p.teamIndex === pickIndex);

    return player ? this.botService.comparePlayers(currentPlayerData, player) : false;
  }

  isChampionBanned(champion: any): boolean {
    return this.getBannedChampions().some(c => c.id === champion.id);
  }

  isChampionPicked(champion: any): boolean {
    const bluePicks = this.getTeamPicks('blue');
    const redPicks = this.getTeamPicks('red');

    // ✅ CORREÇÃO: getTeamPicks agora retorna string[] (championIds), não objects
    const allPicks = [...bluePicks, ...redPicks];
    return allPicks.some(championId => championId === champion.id || championId === champion.key);
  }

  private checkPlayerMatch(teamPlayer: any, searchPlayer: any): boolean {
    // Prioridade 1: PUUID (jogadores humanos)
    if (searchPlayer.puuid && teamPlayer.puuid && teamPlayer.puuid === searchPlayer.puuid) {
      saveLogToRoot(`🎯 [checkPlayerMatch] Match por PUUID: ${searchPlayer.puuid}`);
      return true;
    }

    // Prioridade 2: summonerName (bots e jogadores)
    if (searchPlayer.summonerName && teamPlayer.summonerName && teamPlayer.summonerName === searchPlayer.summonerName) {
      saveLogToRoot(`🎯 [checkPlayerMatch] Match por summonerName: ${searchPlayer.summonerName}`);
      return true;
    }

    // Prioridade 3: gameName#tagLine (jogadores humanos)
    if (searchPlayer.gameName && searchPlayer.tagLine && teamPlayer.gameName && teamPlayer.tagLine) {
      const searchName = `${searchPlayer.gameName}#${searchPlayer.tagLine}`;
      const teamName = `${teamPlayer.gameName}#${teamPlayer.tagLine}`;
      if (searchName === teamName) {
        saveLogToRoot(`🎯 [checkPlayerMatch] Match por gameName#tagLine: ${searchName}`);
        return true;
      }
    }

    // Prioridade 4: displayName (fallback)
    if (searchPlayer.displayName && teamPlayer.displayName && teamPlayer.displayName === searchPlayer.displayName) {
      saveLogToRoot(`🎯 [checkPlayerMatch] Match por displayName: ${searchPlayer.displayName}`);
      return true;
    }

    return false;
  }

  private findPlayerInTeam(team: 'blue' | 'red', player: any): any {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) return null;

    const teamPlayers = team === 'blue' ? currentSession.blueTeam : currentSession.redTeam;
    return teamPlayers.find((p: any) => this.checkPlayerMatch(p, player));
  }

  private findPickInActions(foundPlayer: any, team: 'blue' | 'red'): any | null {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();

    // ✅ PRIORIDADE 1: Buscar em teams.blue/red.players[].actions (estrutura hierárquica MySQL)
    if (currentSession.teams?.[team]?.players) {
      const player = currentSession.teams[team].players.find((p: any) =>
        p.summonerName === foundPlayer.summonerName ||
        p.summonerName === foundPlayer.name ||
        p.summonerName === `${foundPlayer.gameName}#${foundPlayer.tagLine}`
      );

      if (player?.actions) {
        // Buscar a ação de pick completada
        const pickAction = player.actions.find((action: any) =>
          action.type === 'pick' &&
          action.championId &&
          action.championId !== 'SKIPPED' && // ✅ Ignorar picks pulados
          action.status === 'completed'
        );

        if (pickAction) {
          const championId = parseInt(pickAction.championId, 10);
          if (isNaN(championId)) {
            console.warn('⚠️ [findPickInActions] ChampionId inválido:', pickAction.championId);
            return null;
          }
          const champion = this.getChampionFromCache(championId);

          if (champion) {
            return {
              id: champion.key,
              name: champion.name,
              image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
            };
          }
        }
      }
    }

    // ✅ FALLBACK: Buscar em phases (estrutura flat - compatibilidade)
    if (!currentSession.phases?.length) return null;

    const teamNumber = team === 'blue' ? 1 : 2;

    const pickAction = currentSession.phases.find((action: any) => {
      const isCorrectTeam = action.team === teamNumber;
      const isPickAction = action.type === 'pick';
      const hasChampion = action.championId && action.byPlayer;

      const isCorrectPlayer =
        action.byPlayer === foundPlayer.summonerName ||
        action.byPlayer === foundPlayer.name ||
        action.byPlayer === `${foundPlayer.gameName}#${foundPlayer.tagLine}`;

      return isCorrectTeam && isCorrectPlayer && isPickAction && hasChampion;
    });

    if (pickAction) {
      const championId = parseInt(pickAction.championId, 10);
      const champion = this.getChampionFromCache(championId);

      if (champion) {
        return {
          id: champion.key,
          name: champion.name,
          image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
        };
      }

      // Fallback
      return {
        id: pickAction.championId,
        name: `Champion ${pickAction.championId}`,
        image: `${this.dataDragon.baseUrl}/img/champion/Unknown.png`
      };
    }

    return null;
  }

  private findPickInPhases(foundPlayer: any, team: 'blue' | 'red'): any | null {
    // ✅ DESABILITADO: findPickInActions já busca corretamente na nova estrutura
    return null;
  }

  private isPlayerPhase(foundPlayer: any, pickPhase: any, team: 'blue' | 'red'): boolean {
    if (pickPhase.playerIndex !== undefined && foundPlayer.teamIndex !== undefined) {
      const expectedTeamIndex = team === 'blue' ? pickPhase.playerIndex : pickPhase.playerIndex + 5;
      if (foundPlayer.teamIndex === expectedTeamIndex) return true;
    }

    return this.botService.comparePlayerWithId(foundPlayer, pickPhase.playerId || '') ||
      this.botService.comparePlayerWithId(foundPlayer, pickPhase.playerName || '');
  }

  getPlayerPick(team: 'blue' | 'red', player: any): any | null {
    const foundPlayer = this.findPlayerInTeam(team, player);
    if (!foundPlayer) return null;

    // Try to find pick in actions first
    const pickFromActions = this.findPickInActions(foundPlayer, team);
    if (pickFromActions) return pickFromActions;

    // Fallback to phases method
    return this.findPickInPhases(foundPlayer, team);
  }

  // ✅ REMOVIDO: Método duplicado getPlayerBans() - usar getPlayerBans(playerName, teamColor) na seção de métodos hierárquicos

  getCurrentPlayerName(): string {
    // ✅ SIGNALS: Obter valores atuais
    const currentIsEditingMode = this.isEditingMode();
    const currentEditingPlayerData = this.currentEditingPlayer();
    const currentSession = this.session();

    // ✅ LOG DEBUG: Sempre logar a chamada do método
    const debugInfo = {
      isEditingMode: currentIsEditingMode,
      currentEditingPlayer: currentEditingPlayerData,
      sessionExists: !!currentSession,
      currentAction: currentSession?.currentAction,
      phasesLength: currentSession?.phases?.length
    };

    // ✅ CRITICAL: Usar console.log para garantir que aparece nos logs
    console.log('🎯 [getCurrentPlayerName] CHAMADO:', debugInfo);
    saveLogToRoot(`🎯 [getCurrentPlayerName] CHAMADO: ${JSON.stringify(debugInfo)}`);

    if (!currentSession) {
      logDraft('❌ [getCurrentPlayerName] Session não existe');
      console.log('❌ [getCurrentPlayerName] Session não existe');
      saveLogToRoot('❌ [getCurrentPlayerName] Session não existe');
      return 'Jogador Desconhecido';
    }

    // ✅ PRIORIDADE MÁXIMA: Usar currentPlayer do backend se disponível (exceto em modo de edição)
    if (!currentIsEditingMode && currentSession.currentPlayer && typeof currentSession.currentPlayer === 'string') {
      logDraft('✅ [getCurrentPlayerName] Usando currentPlayer do backend:', currentSession.currentPlayer);
      console.log('✅ [getCurrentPlayerName] Usando currentPlayer do backend:', currentSession.currentPlayer);
      saveLogToRoot(`✅ [getCurrentPlayerName] Usando currentPlayer do backend: ${currentSession.currentPlayer}`);
      return currentSession.currentPlayer;
    } else {
      console.log('⚠️ [getCurrentPlayerName] currentPlayer NÃO disponível:', {
        isEditingMode: currentIsEditingMode,
        hasCurrentPlayer: !!currentSession.currentPlayer,
        currentPlayerValue: currentSession.currentPlayer,
        currentPlayerType: typeof currentSession.currentPlayer
      });
      saveLogToRoot(`⚠️ [getCurrentPlayerName] currentPlayer NÃO disponível: isEditingMode=${currentIsEditingMode}, currentPlayer=${currentSession.currentPlayer}`);
    }

    // ✅ PRIORIDADE ALTA: Se estamos em modo de edição, SEMPRE usar os dados do jogador sendo editado
    if (currentIsEditingMode && currentEditingPlayerData) {
      console.log('🚨 [getCurrentPlayerName] MODO EDIÇÃO DETECTADO!', currentEditingPlayerData);
      saveLogToRoot(`🚨 [getCurrentPlayerName] MODO EDIÇÃO DETECTADO: ${JSON.stringify(currentEditingPlayerData)}`);

      logDraft('🎯 [getCurrentPlayerName] MODO EDIÇÃO ATIVO - ignorando currentAction, buscando jogador editado:', currentEditingPlayerData);

      // PRIMEIRO: Tentar encontrar a fase baseada no phaseIndex
      if (currentEditingPlayerData.phaseIndex !== undefined &&
        currentSession.phases &&
        currentSession.phases[currentEditingPlayerData.phaseIndex]) {
        const editPhase = currentSession.phases[currentEditingPlayerData.phaseIndex];
        logDraft('✅ [getCurrentPlayerName] [EDIÇÃO] Encontrado por phaseIndex:', editPhase.playerName || editPhase.playerId);
        return editPhase.playerName || editPhase.playerId || 'Jogador em Edição';
      }

      // SEGUNDO: Buscar por playerId nas fases (busca mais flexível)
      if (currentSession.phases) {
        const editPhase = currentSession.phases.find((phase: any) => {
          // Comparar diferentes formatos de playerId
          const phasePlayerId = phase.playerId || phase.playerName;
          const editPlayerId = currentEditingPlayerData?.playerId;

          logDraft('🔍 [getCurrentPlayerName] [EDIÇÃO] Comparando:', phasePlayerId, 'vs', editPlayerId);

          return phasePlayerId === editPlayerId ||
            phase.playerName === editPlayerId ||
            phase.playerId === editPlayerId;
        });

        if (editPhase) {
          logDraft('✅ [getCurrentPlayerName] [EDIÇÃO] Encontrado por playerId:', editPhase.playerName || editPhase.playerId);
          return editPhase.playerName || editPhase.playerId || 'Jogador em Edição';
        }
      }

      // TERCEIRO: Se ainda não encontrou, usar o playerId diretamente
      logDraft('⚠️ [getCurrentPlayerName] [EDIÇÃO] Jogador não encontrado nas fases, usando ID direto:', currentEditingPlayerData.playerId);
      return currentEditingPlayerData.playerId || 'Jogador em Edição';
    }

    // ✅ CORREÇÃO: Verificar se currentAction é válido (apenas quando NÃO está em modo de edição)
    if (currentSession.currentAction === undefined || currentSession.currentAction === null) {
      logDraft('❌ [getCurrentPlayerName] currentAction inválido:', currentSession.currentAction);
      return 'Jogador Desconhecido';
    }

    // ✅ NOVO: Se o draft está completo (currentAction >= phases.length), não há fase atual
    if (currentSession.currentAction >= currentSession.phases.length) {
      logDraft('🏁 [getCurrentPlayerName] Draft completado - todas as ações concluídas');
      return 'Draft Completo';
    }

    const currentPhase = currentSession.phases[currentSession.currentAction];
    if (!currentPhase) {
      logDraft('❌ [getCurrentPlayerName] Fase atual não encontrada:', {
        currentAction: currentSession.currentAction,
        phasesLength: currentSession.phases?.length || 0,
        phases: currentSession.phases?.slice(0, 3) // Log das primeiras 3 fases para debug
      });
      return 'Jogador Desconhecido';
    }

    // ✅ MELHORADO: Log detalhado da fase atual
    logDraft('🔍 [getCurrentPlayerName] Fase atual:', {
      currentAction: currentSession.currentAction,
      phase: currentPhase,
      playerName: currentPhase.playerName,
      playerId: currentPhase.playerId,
      playerIndex: currentPhase.playerIndex,
      actionIndex: currentPhase.actionIndex,
      team: currentPhase.team,
      action: currentPhase.action
    });

    // ✅ MELHORADO: Priorizar playerName/playerId da fase atual
    if (currentPhase.playerName) {
      logDraft('✅ [getCurrentPlayerName] Usando playerName da fase:', currentPhase.playerName);
      return currentPhase.playerName;
    }

    if (currentPhase.playerId) {
      logDraft('✅ [getCurrentPlayerName] Usando playerId da fase:', currentPhase.playerId);
      return currentPhase.playerId;
    }

    // ✅ FALLBACK: Buscar por playerIndex nos times
    const teamPlayers = currentPhase.team === 'blue' || currentPhase.team === 1 ? currentSession.blueTeam : currentSession.redTeam;

    if (currentPhase.playerIndex !== undefined && teamPlayers?.[currentPhase.playerIndex]) {
      const player = teamPlayers[currentPhase.playerIndex];
      const playerName = player.summonerName || player.name || player.displayName || player.id;

      if (playerName) {
        logDraft('✅ [getCurrentPlayerName] Encontrado por playerIndex:', playerName);
        return playerName;
      }
    }

    // ✅ ÚLTIMO FALLBACK: Buscar por actionIndex nas fases
    if (currentPhase.actionIndex !== undefined) {
      const phaseByActionIndex = currentSession.phases.find((p: any) => p.actionIndex === currentPhase.actionIndex);
      if (phaseByActionIndex && (phaseByActionIndex.playerName || phaseByActionIndex.playerId)) {
        const playerName = phaseByActionIndex.playerName || phaseByActionIndex.playerId;
        logDraft('✅ [getCurrentPlayerName] Encontrado por actionIndex:', playerName);
        return playerName;
      }
    }

    logDraft('❌ [getCurrentPlayerName] Nenhum nome de jogador encontrado para fase:', currentPhase);
    return 'Jogador Desconhecido';
  }

  getCurrentActionText(): string {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) return '';

    const currentPhase = currentSession.phases[currentSession.currentAction];
    if (!currentPhase) return '';

    return currentPhase.action === 'ban' ? 'Banir Campeão' : 'Escolher Campeão';
  }

  getCurrentActionIcon(): string {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) return '';

    const currentPhase = currentSession.phases[currentSession.currentAction];
    if (!currentPhase) return '';

    return currentPhase.action === 'ban' ? '🚫' : '⭐';
  }

  isPlayerBot(player: any): boolean {
    return this.botService.isBot(player);
  }

  getPlayerTeam(): 'blue' | 'red' {
    // ✅ SIGNALS: Obter valores atuais
    const currentPlayerData = this.currentPlayer();
    const currentSession = this.session();
    if (!currentPlayerData || !currentSession) return 'blue';

    const blueTeamPlayer = currentSession.blueTeam.find((p: any) => this.botService.comparePlayers(p, currentPlayerData));
    return blueTeamPlayer ? 'blue' : 'red';
  }

  getPhaseProgress(): number {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession?.phases?.length) return 0;
    return Math.floor((currentSession.currentAction / currentSession.phases.length) * 100);
  }

  // ✅ NOVO: Verifica se estamos na última ação (vigésima) para mostrar botão de confirmação
  isLastAction(): boolean {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession?.phases?.length) return false;
    return currentSession.currentAction >= currentSession.phases.length - 1;
  }

  // ✅ MÉTODOS DE INTERFACE
  onImageError(event: any, champion: any): void {
    event.target.src = 'assets/images/champion-placeholder.svg';
  }

  openChampionModal(): void {
    console.log('🎯🎯🎯 [openChampionModal] BOTÃO CLICADO - Abrindo modal!');
    logDraft('🎯 [openChampionModal] === ABRINDO MODAL DE CAMPEÕES ===');
    saveLogToRoot(`🎯 [openChampionModal] Tentando abrir modal de campeões`);

    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();
    if (!currentSession) {
      console.log('❌ [openChampionModal] Session não existe');
      logDraft('❌ [openChampionModal] Session não existe - não abrindo modal');
      saveLogToRoot(`❌ [openChampionModal] Session não existe`);
      return;
    }

    // ✅ CORREÇÃO: Forçar atualização do estado antes de verificar se é a vez
    this.updateDraftState();

    // ✅ PERMITIR reabrir modal mesmo se não for mais a vez (caso tenha fechado sem querer)
    console.log('✅ [openChampionModal] Abrindo modal - isMyTurn:', this.isMyTurn());

    if (currentSession.phase === 'completed' || currentSession.currentAction >= currentSession.phases.length) {
      console.log('❌ [openChampionModal] Draft completado');
      logDraft('❌ [openChampionModal] Sessão completada ou inválida - não abrindo modal');
      saveLogToRoot(`❌ [openChampionModal] Sessão completada ou inválida. phase=${currentSession.phase}, currentAction=${currentSession.currentAction}, phases.length=${currentSession.phases.length}`);
      return;
    }

    // ✅ SIGNALS: Usar .set() para atualizar signal
    this.showChampionModal.set(true);
    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
    console.log('✅ [openChampionModal] Modal ABERTO! showChampionModal =', this.showChampionModal());
    console.log('⏰ [openChampionModal] Timer atual no modal:', this.timeRemaining());
    logDraft('🎯 [openChampionModal] === FIM DA ABERTURA DO MODAL ===');

    // ✅ CORREÇÃO: Forçar atualização adicional para garantir que o timer seja exibido
    setTimeout(() => {
      this.cdr.detectChanges();
      console.log('⏰ [openChampionModal] Timer após timeout:', this.timeRemaining());
    }, 100);

    // ✅ CORREÇÃO: Forçar atualização adicional para garantir que o timer seja exibido
    setTimeout(() => {
      this.cdr.detectChanges();
      console.log('⏰ [openChampionModal] Timer após segundo timeout:', this.timeRemaining());
    }, 500);
    saveLogToRoot(`✅ [openChampionModal] Modal aberto com sucesso. showChampionModal=${this.showChampionModal()}`);
  }

  openConfirmationModal(): void {
    logDraft('🎯 [openConfirmationModal] === ABRINDO MODAL DE CONFIRMAÇÃO ===');

    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();

    console.log('🟢 [openConfirmationModal] Abrindo modal - session atual:', {
      hasSession: !!currentSession,
      sessionId: currentSession?.id || currentSession?.matchId,
      hasTeams: !!currentSession?.teams,
      bluePlayersCount: currentSession?.teams?.blue?.players?.length || 0,
      redPlayersCount: currentSession?.teams?.red?.players?.length || 0
    });

    // ✅ NOVO: Sincronizar dados antes de abrir modal
    this.syncConfirmationData();

    // ✅ CRÍTICO: Invalidar cache do modal ANTES de abrir para garantir dados frescos
    const confirmationModalRef = this.confirmationModal();
    if (confirmationModalRef) {
      setTimeout(() => {
        if (typeof (confirmationModalRef as any).forceRefresh === 'function') {
          (confirmationModalRef as any).forceRefresh();
          console.log('✅ [openConfirmationModal] Cache do modal invalidado - dados serão recalculados');
        }
      }, 0);
    }

    // ✅ SIGNALS: Usar .set() para atualizar signal
    this.showConfirmationModal.set(true);
    this.cdr.markForCheck();

    console.log('✅ [openConfirmationModal] Modal aberto');
  }

  // ✅ NOVO: Método para sincronizar dados de confirmação
  private async syncConfirmationData(): Promise<void> {
    try {
      if (!this.matchId) return;

      logDraft('🔄 [syncConfirmationData] Sincronizando dados de confirmação...');

      const response = await firstValueFrom(this.http.get(`${this.baseUrl}/match/${this.matchId}/confirmation-status`, {
        headers: this.apiService.getAuthenticatedHeaders()
      }));

      if (response && (response as any).confirmationData) {
        this.confirmationData = (response as any).confirmationData;
        logDraft('✅ [syncConfirmationData] Dados de confirmação sincronizados:', this.confirmationData);
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
        this.cdr.markForCheck();
      }
    } catch (error) {
      logDraft('❌ [syncConfirmationData] Erro ao sincronizar dados de confirmação:', error);
    }
  }

  // ✅ MÉTODOS DE AÇÃO
  async onanySelected(champion: any): Promise<void> {
    console.log('�🔴🔴 [CHAMPION-SELECTED] === EVENTO RECEBIDO ===');
    console.log('🔴 [CHAMPION-SELECTED] Champion:', champion);
    console.log('🔴 [CHAMPION-SELECTED] Champion.name:', champion?.name);
    console.log('🔴 [CHAMPION-SELECTED] Champion.id:', champion?.id);
    console.log('🔴 [CHAMPION-SELECTED] Champion.key:', champion?.key);
    console.log('🔴 [CHAMPION-SELECTED] currentPlayer:', this.currentPlayer);
    console.log('🔴 [CHAMPION-SELECTED] matchId:', this.matchId);
    console.log('🔴 [CHAMPION-SELECTED] isEditingMode:', this.isEditingMode);
    console.log('🔴 [CHAMPION-SELECTED] currentEditingPlayer:', this.currentEditingPlayer);
    console.log('🔴 [CHAMPION-SELECTED] session:', this.session);

    console.log('�🚀🚀🚀 [onanySelected] MÉTODO CHAMADO!');
    console.log('🚀 Champion:', champion);
    console.log('🚀 currentPlayer:', this.currentPlayer);
    console.log('🚀 matchId:', this.matchId);

    logDraft('🎯 [onanySelected] === CAMPEÃO SELECIONADO ===');
    logDraft('🎯 [onanySelected] Campeão selecionado:', champion.name);

    // ✅ SIGNALS: Obter valores atuais
    const currentSession = this.session();
    const currentPlayerData = this.currentPlayer();
    const currentMatchId = this.matchId();
    const isEditing = this.isEditingMode();

    // ✅ LOGS DETALHADOS DE DEBUG
    const currentPhasePreview = currentSession?.phases?.[currentSession?.currentAction];
    saveLogToRoot(`\n========== [onanySelected] INÍCIO DA AÇÃO ==========`);
    saveLogToRoot(`🎯 Campeão: ${champion.name} (ID: ${champion.id})`);
    saveLogToRoot(`🎯 MatchId: ${currentMatchId}`);
    saveLogToRoot(`🎯 Current Action Index: ${currentSession?.currentAction}`);
    saveLogToRoot(`🎯 Fase Atual: ${currentPhasePreview?.action} (Team: ${currentPhasePreview?.team})`);
    saveLogToRoot(`🎯 Jogador da Vez: ${currentPhasePreview?.playerName} (ID: ${currentPhasePreview?.playerId})`);
    saveLogToRoot(`🎯 Current Player: ${currentPlayerData?.summonerName || currentPlayerData?.displayName}`);
    saveLogToRoot(`🎯 Is Editing Mode: ${isEditing}`);
    saveLogToRoot(`🎯 Total Phases: ${currentSession?.phases?.length || 0}`);
    saveLogToRoot(`====================================================\n`);

    if (!currentSession) {
      logDraft('❌ [onanySelected] Session não existe');
      saveLogToRoot(`❌ [onanySelected] Session não existe`);
      return;
    }

    // ✅ SIGNALS: Obter editingPlayer
    const editingPlayer = this.currentEditingPlayer();

    // ✅ NOVO: Verificar se estamos em modo de edição
    if (isEditing && editingPlayer) {
      logDraft('🔄 [onanySelected] Modo edição - sobrescrevendo pick anterior');
      saveLogToRoot(`🔄 [onanySelected] Editando pick de ${editingPlayer.playerId} para ${champion.name}`);

      await this.updatePlayerPick(editingPlayer.playerId, champion);

      // ✅ SIGNALS: Resetar modo de edição (modal será reaberto por updatePlayerPick)
      this.isEditingMode.set(false);
      this.currentEditingPlayer.set(null);
      this.showChampionModal.set(false);
      // ❌ REMOVIDO: this.showConfirmationModal.set(true);
      // → updatePlayerPick já reabre o modal após atualizar session

      // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
      this.cdr.markForCheck();
      return;
    }

    // ✅ NOVO: Verificar se estamos em draft completado (modo confirmação)
    const isDraftCompleted = currentSession.phase === 'completed' ||
      currentSession.currentAction >= (currentSession.phases?.length || 0);

    if (isDraftCompleted) {
      logDraft('🔄 [onanySelected] Draft completado - editando pick via botão');
      saveLogToRoot(`🔄 [onanySelected] Draft completado - editando pick para campeão ${champion.name}`);
      await this.changePlayerPick(Number(champion.id));
      return;
    }

    // #region agent log
    fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2477', 'message': 'onanySelected: entrada', 'data': { 'currentAction': currentSession.currentAction, 'phasesLength': currentSession.phases?.length, 'championId': champion.id, 'championKey': champion.key }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
    // #endregion

    const currentPhase = currentSession.phases[currentSession.currentAction];
    if (!currentPhase) {
      logDraft('❌ [onanySelected] Fase atual não existe');
      saveLogToRoot(`❌ [onanySelected] Fase atual não existe para currentAction=${currentSession.currentAction}`);
      // #region agent log
      fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2481', 'message': 'onanySelected: fase não existe', 'data': { 'currentAction': currentSession.currentAction, 'phasesLength': currentSession.phases?.length }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
      // #endregion
      return;
    }

    // ✅ NOVO: Log detalhado da fase atual
    saveLogToRoot(`🎯 [onanySelected] Fase atual: ${JSON.stringify(currentPhase)}`);

    // ✅ CRÍTICO: Validar que a fase tem o campo 'action' ou 'type'
    const actionType = currentPhase.action || currentPhase.type;
    saveLogToRoot(`🔍 [onanySelected] Tipo de ação detectado: action=${currentPhase.action}, type=${currentPhase.type}, actionType=${actionType}`);

    // #region agent log
    fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2488', 'message': 'onanySelected: validando actionType', 'data': { 'action': currentPhase.action, 'type': currentPhase.type, 'actionType': actionType, 'isValid': actionType === 'ban' || actionType === 'pick' }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
    // #endregion

    if (!actionType || (actionType !== 'ban' && actionType !== 'pick')) {
      logDraft(`❌ [onanySelected] Fase atual não tem tipo de ação válido: ${JSON.stringify(currentPhase)}`);
      saveLogToRoot(`❌ [onanySelected] Fase atual não tem tipo de ação válido. action=${currentPhase.action}, type=${currentPhase.type}`);
      // #region agent log
      fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2492', 'message': 'onanySelected: actionType inválido', 'data': { 'action': currentPhase.action, 'type': currentPhase.type, 'actionType': actionType, 'currentPhase': JSON.stringify(currentPhase) }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
      // #endregion
      this.isWaitingBackend.set(false);
      return;
    }

    // ✅ MELHORADO: Atualizar fase local
    currentPhase.champion = champion;
    currentPhase.locked = true;
    currentPhase.timeRemaining = 0;
    this.showChampionModal.set(false);

    if (!this.botService.isBot(currentPlayerData)) {
      this.isWaitingBackend.set(true);
    }

    // ✅ CORREÇÃO: Garantir que matchId seja sempre válido
    const matchData = this.matchData();
    const effectiveMatchId = currentMatchId || matchData?.matchId || matchData?.id;
    if (effectiveMatchId) {
      saveLogToRoot(`🎯 [onanySelected] Usando matchId: ${effectiveMatchId}`);
      try {
        // 🔍 DEBUG: Mostrar TODO o conteúdo de currentPlayer
        saveLogToRoot(`🔍 [onanySelected] currentPlayer COMPLETO: ${JSON.stringify(currentPlayerData, null, 2)}`);
        saveLogToRoot(`🔍 [onanySelected] currentPhase.playerName: ${currentPhase.playerName}`);
        saveLogToRoot(`🔍 [onanySelected] currentPhase.playerId: ${currentPhase.playerId}`);

        // ✅ CORREÇÃO CRÍTICA: Buscar dados do LCU diretamente para garantir identificação correta
        let playerIdentifier = '';

        try {
          // ✅ PRIORIDADE 1: Buscar do LCU via Electron (mais confiável)
          if ((window as any).electronAPI?.lcu?.getCurrentSummoner) {
            const lcuSummoner = await (window as any).electronAPI.lcu.getCurrentSummoner();
            if (lcuSummoner?.gameName && lcuSummoner?.tagLine) {
              playerIdentifier = `${lcuSummoner.gameName}#${lcuSummoner.tagLine}`;
              saveLogToRoot(`🎯 [onanySelected] Usando LCU gameName#tagLine: ${playerIdentifier}`);
            } else if (lcuSummoner?.displayName) {
              playerIdentifier = lcuSummoner.displayName;
              saveLogToRoot(`🎯 [onanySelected] Usando LCU displayName: ${playerIdentifier}`);
            }
          }
        } catch (lcuError) {
          saveLogToRoot(`⚠️ [onanySelected] Erro ao buscar LCU: ${lcuError}`);
        }

        // ✅ PRIORIDADE 2: Se não conseguiu do LCU, tentar outras fontes
        if (!playerIdentifier) {
          // Prioridade 2a: gameName#tagLine do currentPlayerData
          if (currentPlayerData?.gameName && currentPlayerData?.tagLine) {
            playerIdentifier = `${currentPlayerData.gameName}#${currentPlayerData.tagLine}`;
            saveLogToRoot(`🎯 [onanySelected] Usando currentPlayerData gameName#tagLine: ${playerIdentifier}`);
          } else if (currentPlayerData?.displayName) {
            // Prioridade 2b: displayName (pode incluir tag)
            playerIdentifier = currentPlayerData.displayName;
            saveLogToRoot(`🎯 [onanySelected] Usando currentPlayerData displayName: ${playerIdentifier}`);
          } else if (currentPhase.playerName) {
            // Prioridade 2c: playerName da fase (vem do backend com formato correto)
            playerIdentifier = currentPhase.playerName;
            saveLogToRoot(`🎯 [onanySelected] Usando playerName da fase: ${playerIdentifier}`);
          } else if (currentPhase.playerId) {
            // Prioridade 2d: playerId da fase
            playerIdentifier = currentPhase.playerId;
            saveLogToRoot(`🎯 [onanySelected] Usando playerId da fase: ${playerIdentifier}`);
          } else if (currentPlayerData?.summonerName) {
            // Prioridade 2e: summonerName (pode não ter tag)
            playerIdentifier = currentPlayerData.summonerName;
            saveLogToRoot(`🎯 [onanySelected] Usando summonerName: ${playerIdentifier}`);
          } else if (currentPlayerData?.puuid) {
            // Última opção: PUUID
            playerIdentifier = currentPlayerData.puuid;
            saveLogToRoot(`🎯 [onanySelected] Usando PUUID como fallback: ${playerIdentifier}`);
          }
        }

        if (!playerIdentifier) {
          logDraft('❌ [onanySelected] Não foi possível identificar o jogador');
          saveLogToRoot(`❌ [onanySelected] Não foi possível identificar o jogador - abortando`);
          this.isWaitingBackend.set(false);
          return;
        }

        // CRÍTICO: Converter champion.key para número (backend espera int)
        // champion.key é o ID numérico do campeão (ex: "1", "2", "3")
        // champion.id é o nome do campeão no Data Dragon (ex: "Aatrox", "Ahri")
        const championIdNumber = parseInt(champion.key || champion.id, 10);

        if (isNaN(championIdNumber) || championIdNumber < 1) {
          logDraft(`❌ [onanySelected] Champion ID inválido: ${champion.key || champion.id}`);
          saveLogToRoot(`❌ [onanySelected] Champion ID inválido: ${champion.key || champion.id} - abortando`);
          this.isWaitingBackend.set(false);
          return;
        }

        // ✅ CRÍTICO: Garantir que o campo 'action' seja sempre preenchido
        // O backend exige 'action' como 'ban' ou 'pick'
        const actionType = currentPhase.action || currentPhase.type;
        if (!actionType || (actionType !== 'ban' && actionType !== 'pick')) {
          logDraft(`❌ [onanySelected] Tipo de ação inválido ou ausente: ${actionType}`);
          saveLogToRoot(`❌ [onanySelected] Tipo de ação inválido ou ausente: ${actionType} - abortando`);
          this.isWaitingBackend.set(false);
          return;
        }

        const url = `${this.baseUrl}/match/draft-action`;
        const requestData = {
          matchId: effectiveMatchId,
          playerId: playerIdentifier,
          championId: championIdNumber,  // ✅ Usando ID numérico do campeão (champion.key convertido para int)
          action: actionType,  // ✅ Garantido que seja 'ban' ou 'pick'
          actionIndex: currentSession.currentAction
        };

        saveLogToRoot(`🎯 [onanySelected] Champion ID convertido: ${champion.key || champion.id} -> ${championIdNumber}`);

        // #region agent log
        fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2595', 'message': 'onanySelected: antes de enviar POST', 'data': { 'url': url, 'requestData': requestData, 'hasAction': !!requestData.action, 'actionValue': requestData.action }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
        // #endregion

        console.log('📡📡📡 [onanySelected] ENVIANDO PARA BACKEND!');
        console.log('📡 URL:', url);
        console.log('📡 Request:', requestData);
        console.log('📡 Headers:', this.apiService.getAuthenticatedHeaders());
        logDraft('🎯 [onanySelected] Enviando ação para backend:', requestData);
        saveLogToRoot(`🎯 [onanySelected] === ENVIANDO POST === URL: ${url}`);
        saveLogToRoot(`🎯 [onanySelected] Request Data: ${JSON.stringify(requestData)}`);
        saveLogToRoot(`🎯 [onanySelected] Headers: ${JSON.stringify(this.apiService.getAuthenticatedHeaders())}`);

        try {
          const response = await firstValueFrom(this.http.post(url, requestData, {
            headers: {
              ...this.apiService.getAuthenticatedHeaders(),
              'Accept': 'application/json',
              'Content-Type': 'application/json'
            }
          }));

          console.log('✅✅✅ [onanySelected] RESPOSTA RECEBIDA:', response);

          // ✅ LOGS DETALHADOS DA RESPOSTA
          saveLogToRoot(`\n========== [onanySelected] RESPOSTA DO BACKEND ==========`);
          saveLogToRoot(`✅ Status: SUCCESS`);
          saveLogToRoot(`✅ Resposta completa: ${JSON.stringify(response, null, 2)}`);
          saveLogToRoot(`=========================================================\n`);

          logDraft('✅ [onanySelected] Ação enviada para backend com sucesso');

          // ✅ OTIMIZAÇÃO: Sincronização imediata após ação + retry automático
          this.syncSessionWithRetry();

          // ✅ MELHORADO: Encerrar loading assim que o backend confirmar
          // (sem atraso artificial para deixar o feedback visual mais rápido)
          this.isWaitingBackend.set(false);
          logDraft('✅ [onanySelected] Loading finalizado');
          saveLogToRoot(`✅ [onanySelected] Loading finalizado`);
        } catch (httpError: any) {
          // #region agent log
          fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2623', 'message': 'onanySelected: erro HTTP', 'data': { 'status': httpError?.status, 'statusText': httpError?.statusText, 'message': httpError?.message, 'error': httpError?.error }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
          // #endregion
          // Re-throw para o catch externo processar
          throw httpError;
        }
      } catch (error: any) {
        logDraft('❌ [onanySelected] Erro ao enviar para backend:', error);
        console.error('❌❌❌ [onanySelected] ERRO COMPLETO:', error);
        console.error('❌❌❌ [onanySelected] Error status:', error?.status);
        console.error('❌❌❌ [onanySelected] Error message:', error?.message);
        console.error('❌❌❌ [onanySelected] Error error:', error?.error);
        saveLogToRoot(`❌ [onanySelected] Erro: ${JSON.stringify(error, null, 2)}`);
        saveLogToRoot(`❌ [onanySelected] Error status: ${error?.status}`);
        saveLogToRoot(`❌ [onanySelected] Error message: ${error?.message}`);
        saveLogToRoot(`❌ [onanySelected] Error error: ${JSON.stringify(error?.error, null, 2)}`);

        // #region agent log
        fetch('http://127.0.0.1:7242/ingest/1c9fdd08-b1e1-44bf-90ef-023a6eec95c9', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ location: 'draft-pick-ban.ts:2627', 'message': 'onanySelected: erro capturado', 'data': { 'status': error?.status, 'statusText': error?.statusText, 'message': error?.message, 'error': error?.error }, timestamp: Date.now(), sessionId: 'debug-session', runId: 'run1', hypothesisId: 'G' }) }).catch(() => { });
        // #endregion

        // ✅ NOVO: Fallback para erro de autorização
        if (error?.error?.error?.includes('não autorizado') || error?.status === 400 || error?.status === 422) {
          saveLogToRoot(`🔄 [onanySelected] Erro de autorização detectado - tentando com playerId da fase`);

          // CRÍTICO: Recalcular championIdNumber no fallback também
          const fallbackChampionIdNumber = parseInt(champion.key || champion.id, 10);

          // Reconstruir URL e requestData no escopo correto
          // ✅ CRÍTICO: Garantir que o campo 'action' seja sempre preenchido no fallback também
          const fallbackActionType = currentPhase.action || currentPhase.type;
          if (!fallbackActionType || (fallbackActionType !== 'ban' && fallbackActionType !== 'pick')) {
            saveLogToRoot(`❌ [onanySelected] Fallback: Tipo de ação inválido ou ausente: ${fallbackActionType}`);
            this.isWaitingBackend.set(false);
            return;
          }

          const fallbackUrl = `${this.baseUrl}/match/draft-action`;
          const fallbackRequestData = {
            matchId: effectiveMatchId,
            playerId: currentPhase.playerName || currentPhase.playerId,
            championId: fallbackChampionIdNumber,  // ✅ Usando ID numérico do campeão (champion.key convertido para int)
            action: fallbackActionType,  // ✅ Garantido que seja 'ban' ou 'pick'
            actionIndex: currentSession.currentAction
          };

          try {
            saveLogToRoot(`🔄 [onanySelected] Tentativa fallback: ${JSON.stringify(fallbackRequestData)}`);
            const fallbackResponse = await firstValueFrom(this.http.post(fallbackUrl, fallbackRequestData, {
              headers: this.apiService.getAuthenticatedHeaders()
            }));
            saveLogToRoot(`✅ [onanySelected] Fallback bem-sucedido: ${JSON.stringify(fallbackResponse)}`);

            // Se o fallback funcionar, seguir o fluxo normal
            this.syncSessionWithRetry();
            this.isWaitingBackend.set(false);
            logDraft('✅ [onanySelected] Loading finalizado (fallback)');
            saveLogToRoot(`✅ [onanySelected] Loading finalizado (fallback)`);
            return;
          } catch (fallbackError) {
            saveLogToRoot(`❌ [onanySelected] Fallback também falhou: ${fallbackError}`);
          }
        }

        this.isWaitingBackend.set(false);
      }
    } else {
      logDraft('❌ [onanySelected] Nenhum matchId disponível');
      saveLogToRoot(`❌ [onanySelected] Nenhum matchId disponível`);
      this.isWaitingBackend.set(false);
    }
  }

  // ✅ REMOVIDO: onEditRequested - não é mais necessário, o backend controla tudo

  completePickBan() {
    // ✅ SIGNALS: Obter valor atual da sessão
    const currentSession = this.session();

    this.onPickBanComplete.emit({
      session: currentSession,
      blueTeam: currentSession?.blueTeam,
      redTeam: currentSession?.redTeam
    });
  }

  cancelPickBan() {
    this.onPickBanCancel.emit();
  }

  // ✅ NOVO: Métodos para modal de confirmação
  onConfirmationModalClose(): void {
    logDraft('🎯 [onConfirmationModalClose] Fechando modal de confirmação');
    this.showConfirmationModal.set(false);
    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  async onConfirmationModalConfirm(): Promise<void> {
    logDraft('🎯 [onConfirmationModalConfirm] === CONFIRMANDO DRAFT ===');
    saveLogToRoot(`✅ [onConfirmationModalConfirm] Jogador confirmando draft`);

    // ✅ SIGNALS: Obter valores atuais
    const currentMatchId = this.matchId();
    const currentPlayerData = this.currentPlayer();

    try {
      if (!currentMatchId || !currentPlayerData) {
        throw new Error('matchId ou currentPlayer não disponível');
      }

      const playerId = currentPlayerData.id?.toString() ||
        (currentPlayerData.gameName && currentPlayerData.tagLine
          ? `${currentPlayerData.gameName}#${currentPlayerData.tagLine}`
          : currentPlayerData.summonerName || currentPlayerData.name);

      const response = await firstValueFrom(this.http.post(`${this.baseUrl}/match/confirm-draft`, {
        matchId: currentMatchId,
        playerId: playerId
      }, {
        headers: this.apiService.getAuthenticatedHeaders()
      }));

      logDraft('✅ [onConfirmationModalConfirm] Draft confirmado com sucesso:', response);
      saveLogToRoot(`✅ [onConfirmationModalConfirm] Draft confirmado com sucesso: ${JSON.stringify(response)}`);

      // ✅ SIGNALS: Obter referência do modal
      const confirmationModalRef = this.confirmationModal();

      // ✅ NOVO: Atualizar estado do modal de confirmação
      const responseData = response as any;
      if (confirmationModalRef) {
        confirmationModalRef.updateConfirmationState(
          responseData.success || false,
          responseData.allConfirmed || false
        );
      }

      // Modal será fechado automaticamente quando receber WebSocket de que todos confirmaram
      // ou permanecerá aberto aguardando outros jogadores
    } catch (error) {
      logDraft('❌ [onConfirmationModalConfirm] Erro ao confirmar draft:', error);
      saveLogToRoot(`❌ [onConfirmationModalConfirm] Erro: ${JSON.stringify(error)}`);

      // ✅ SIGNALS: Obter referência do modal
      const confirmationModalRef = this.confirmationModal();

      // ✅ NOVO: Atualizar estado em caso de erro
      if (confirmationModalRef) {
        confirmationModalRef.updateConfirmationState(false, false);
      }
    }
  }

  onConfirmationModalCancel(): void {
    logDraft('🎯 [onConfirmationModalCancel] === CANCELANDO PARTIDA ===');
    saveLogToRoot(`❌ [onConfirmationModalCancel] Jogador cancelando partida`);
    this.showConfirmationModal.set(false);
    this.onPickBanCancel.emit();
  }

  async onConfirmationModalEditPick(data: { playerId: string, phaseIndex: number }): Promise<void> {
    console.log('🔵 [EDIT-PICK] === RECEBIDO EVENTO DE EDIÇÃO ===');
    console.log('🔵 [EDIT-PICK] Data:', data);
    console.log('🔵 [EDIT-PICK] playerId:', data.playerId);
    console.log('🔵 [EDIT-PICK] phaseIndex:', data.phaseIndex);

    logDraft('🎯 [onConfirmationModalEditPick] === EDITANDO PICK ===', data);
    saveLogToRoot(`✏️ [onConfirmationModalEditPick] Editando pick: ${JSON.stringify(data)}`);

    // ✅ PRIMEIRO: Log do estado atual ANTES de qualquer alteração
    console.log('🔵 [EDIT-PICK] Estado ANTES:', {
      showChampionModal: this.showChampionModal(),
      showConfirmationModal: this.showConfirmationModal(),
      isEditingMode: this.isEditingMode()
    });
    saveLogToRoot(`🔍 [onConfirmationModalEditPick] ANTES: showChampionModal=${this.showChampionModal()}, showConfirmationModal=${this.showConfirmationModal()}, isEditingMode=${this.isEditingMode()}`);

    // ✅ CRÍTICO: Definir modo de edição PRIMEIRO para bloquear updateInterfaceState
    this.isEditingMode.set(true);
    console.log('🔵 [EDIT-PICK] Modo de edição ATIVADO!');
    saveLogToRoot(`🔒 [onConfirmationModalEditPick] MODO EDIÇÃO ATIVADO: isEditingMode=${this.isEditingMode()}`);

    // ✅ SIGNALS: Armazenar dados da edição ANTES de alterar modais
    this.currentEditingPlayer.set({
      playerId: data.playerId,
      phaseIndex: data.phaseIndex
    });
    saveLogToRoot(`📦 [onConfirmationModalEditPick] Dados de edição armazenados: ${JSON.stringify(this.currentEditingPlayer())}`);

    // ✅ SIGNALS: Capturar session para validação
    const currentSession = this.session();

    // ✅ VERIFICAR: Buscar informações do jogador nas fases para validação
    if (currentSession?.phases && data.phaseIndex !== undefined && currentSession.phases[data.phaseIndex]) {
      const targetPhase = currentSession.phases[data.phaseIndex];
      saveLogToRoot(`🔍 [onConfirmationModalEditPick] Jogador encontrado: ${JSON.stringify({
        phaseIndex: data.phaseIndex,
        playerId: targetPhase.playerId,
        playerName: targetPhase.playerName,
        action: targetPhase.action,
        champion: targetPhase.champion?.name
      })}`);
    } else {
      saveLogToRoot(`⚠️ [onConfirmationModalEditPick] AVISO: Fase não encontrada para phaseIndex=${data.phaseIndex}`);
    }

    // ✅ SIGNALS: ALTERAR MODAIS - Fechar confirmação e abrir campeão
    this.showConfirmationModal.set(false);
    this.showChampionModal.set(true);
    saveLogToRoot(`🔄 [onConfirmationModalEditPick] MODAIS ALTERADOS: showChampionModal=${this.showChampionModal()}, showConfirmationModal=${this.showConfirmationModal()}`);

    logDraft('✅ [onConfirmationModalEditPick] Modal de edição configurado');
    saveLogToRoot(`✅ [onConfirmationModalEditPick] Modo edição ativado para jogador: ${data.playerId}`);

    // ✅ DIAGNÓSTICO: Verificar condições do template ANTES de detectChanges
    const sessionOk = currentSession ? 'true' : 'false';
    const phaseOk = currentSession?.phase !== 'completed' ? 'true' : 'false';
    const actionOk = currentSession ? currentSession.currentAction < currentSession.phases.length : 'session_null';
    saveLogToRoot(`🔍 [onConfirmationModalEditPick] CONDIÇÕES TEMPLATE: isVisible=${this.showChampionModal()}, session=${sessionOk}, phase!='completed'=${phaseOk}, currentAction<phases.length=${actionOk}`);

    // ✅ FORÇAR detecção de mudanças IMEDIATAMENTE (OnPush)
    this.cdr.markForCheck();
    saveLogToRoot(`🔄 [onConfirmationModalEditPick] Detecção de mudanças forçada`);

    // ✅ VERIFICAÇÃO: Timeout para garantir que o estado não foi sobrescrito
    setTimeout(() => {
      const currentSession2 = this.session();
      saveLogToRoot(`🕒 [onConfirmationModalEditPick] VERIFICAÇÃO (100ms): showChampionModal=${this.showChampionModal()}, showConfirmationModal=${this.showConfirmationModal()}, isEditingMode=${this.isEditingMode()}`);

      // ✅ DIAGNÓSTICO: Verificar condições do template APÓS timeout
      const sessionOk2 = currentSession2 ? 'true' : 'false';
      const phaseOk2 = currentSession2?.phase !== 'completed' ? 'true' : 'false';
      const actionOk2 = currentSession2 ? currentSession2.currentAction < currentSession2.phases.length : 'session_null';
      saveLogToRoot(`🔍 [onConfirmationModalEditPick] CONDIÇÕES TEMPLATE (100ms): isVisible=${this.showChampionModal()}, session=${sessionOk2}, phase!='completed'=${phaseOk2}, currentAction<phases.length=${actionOk2}`);

      if (!this.showChampionModal() || this.showConfirmationModal() || !this.isEditingMode()) {
        saveLogToRoot(`🚨 [onConfirmationModalEditPick] ESTADO INCORRETO - CORRIGINDO`);
        this.isEditingMode.set(true);
        this.showChampionModal.set(true);
        this.showConfirmationModal.set(false);
        // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
        this.cdr.markForCheck();
        saveLogToRoot(`🔧 [onConfirmationModalEditPick] Estado corrigido`);
      }
    }, 100);

    // ✅ NOVO: Adicionar timeout adicional para garantir estabilidade
    setTimeout(() => {
      this.cdr.detectChanges();
      saveLogToRoot(`🔄 [onConfirmationModalEditPick] Detecção de mudanças forçada novamente (200ms)`);
    }, 200);
  }

  // ✅ NOVO: Método para atualizar estado do draft
  async onConfirmationModalRefresh(): Promise<void> {
    logDraft('🔄 [onConfirmationModalRefresh] === ATUALIZANDO ESTADO DO DRAFT ===');
    saveLogToRoot(`🔄 [onConfirmationModalRefresh] Solicitando atualização do estado do draft`);

    try {
      // ✅ CRÍTICO: NÃO forçar sync HTTP - aguardar WebSocket + ngOnChanges
      // await this.syncSessionWithBackend();

      // ✅ CRÍTICO: Invalidar caches do modal de confirmação (OnPush)
      this.cdr.markForCheck();

      logDraft('✅ [onConfirmationModalRefresh] Estado do draft atualizado com sucesso');
      saveLogToRoot(`✅ [onConfirmationModalRefresh] Estado atualizado`);
    } catch (error) {
      logDraft('❌ [onConfirmationModalRefresh] Erro ao atualizar estado:', error);
      saveLogToRoot(`❌ [onConfirmationModalRefresh] Erro: ${error}`);
    }
  }

  // ✅ NOVO: Método para alterar pick no backend
  async changePlayerPick(championId: number): Promise<void> {
    logDraft('🔄 [changePlayerPick] === ALTERANDO PICK ===');
    saveLogToRoot(`🔄 [changePlayerPick] Alterando pick para campeão ${championId}`);

    try {
      if (!this.matchId || !this.currentPlayer) {
        throw new Error('matchId ou currentPlayer não disponível');
      }

      // ✅ SIGNALS: Capturar sinais de jogador e edição
      const currentPlayerData = this.currentPlayer();
      const currentEditingPlayerData = this.currentEditingPlayer();
      const currentSession = this.session();

      const playerId = currentPlayerData.id?.toString() ||
        (currentPlayerData.gameName && currentPlayerData.tagLine
          ? `${currentPlayerData.gameName}#${currentPlayerData.tagLine}`
          : currentPlayerData.summonerName || currentPlayerData.name);

      // ✅ CORREÇÃO: Encontrar o phaseIndex correto do pick do jogador
      let actionIndex = 0;
      if (currentEditingPlayerData?.phaseIndex !== undefined) {
        actionIndex = currentEditingPlayerData.phaseIndex;
        logDraft(`✅ [changePlayerPick] Usando phaseIndex do currentEditingPlayer: ${actionIndex}`);
      } else if (currentSession?.phases) {
        // Buscar o phaseIndex do pick do jogador atual
        const playerPickPhase = currentSession.phases.findIndex((phase: any) => {
          const isPick = phase.type === 'pick' || phase.action === 'pick';
          const matchesPlayer = phase.playerId === playerId ||
            phase.playerName === playerId ||
            phase.byPlayer === playerId;
          return isPick && matchesPlayer;
        });

        if (playerPickPhase !== -1) {
          actionIndex = playerPickPhase;
          logDraft(`✅ [changePlayerPick] PhaseIndex encontrado: ${actionIndex}`);
        } else {
          logDraft(`⚠️ [changePlayerPick] PhaseIndex não encontrado, usando 0 como padrão`);
        }
      }

      const response = await firstValueFrom(this.http.post(`${this.baseUrl}/match/draft-action`, {
        matchId: this.matchId,
        playerId: playerId,
        championId: championId,
        action: 'pick', // Para changePlayerPick sempre é pick
        actionIndex: actionIndex // ✅ CORREÇÃO: Usar phaseIndex correto
      }, {
        headers: this.apiService.getAuthenticatedHeaders()
      }));

      logDraft('✅ [changePlayerPick] Pick alterado com sucesso:', response);
      saveLogToRoot(`✅ [changePlayerPick] Pick alterado com sucesso: ${JSON.stringify(response)}`);

      // ✅ CRÍTICO: Atualizar session local IMEDIATAMENTE após sucesso (antes do WebSocket)
      if (currentSession && currentSession.phases && actionIndex >= 0 && actionIndex < currentSession.phases.length) {
        const phase = currentSession.phases[actionIndex];
        if (phase) {
          // Buscar campeão no cache (mesma técnica usada em getBannedChampions)
          const champion = this.getChampionFromCache(championId);
          if (champion) {
            // ✅ Atualizar phase local com nova referência
            phase.champion = {
              id: champion.key || champion.id,
              name: champion.name,
              key: champion.key
            };
            phase.championId = championId.toString();

            logDraft(`✅ [changePlayerPick] Session atualizada localmente para phaseIndex ${actionIndex}`);

            // ✅ CRÍTICO: Atualizar teams ANTES de criar nova referência de session
            let updatedTeams = currentSession.teams;
            if (currentSession.teams && currentEditingPlayerData) {
              // ✅ CORREÇÃO: Normalizar playerId para comparação (pode vir como gameName#tagLine ou summonerName)
              const normalizePlayerId = (p: any): string => {
                if (p.gameName && p.tagLine) return `${p.gameName}#${p.tagLine}`;
                return p.summonerName || p.name || '';
              };

              const team = currentSession.blueTeam?.some((p: any) => {
                const normalizedPlayerId = normalizePlayerId(p);
                return normalizedPlayerId === playerId || p.summonerName === playerId || p.name === playerId;
              }) ? 'blue' : 'red';

              if (currentSession.teams[team]?.players) {
                // ✅ CORREÇÃO: Buscar player usando comparação normalizada
                const player = currentSession.teams[team].players.find((p: any) => {
                  const normalizedPlayerId = normalizePlayerId(p);
                  return normalizedPlayerId === playerId || p.summonerName === playerId || p.name === playerId;
                });

                console.log('🔍 [changePlayerPick] Buscando player:', {
                  searchPlayerId: playerId,
                  team: team,
                  playersInTeam: currentSession.teams[team].players.length,
                  foundPlayer: player ? {
                    summonerName: player.summonerName,
                    name: player.name,
                    gameName: player.gameName,
                    tagLine: player.tagLine,
                    normalizedId: normalizePlayerId(player),
                    hasActions: !!player.actions,
                    actionsCount: player.actions?.length || 0
                  } : null
                });

                if (player?.actions) {
                  const pickActionIndex = player.actions.findIndex((a: any) => a.type === 'pick' && a.status === 'completed');
                  if (pickActionIndex !== -1) {
                    const pickAction = player.actions[pickActionIndex];

                    // ✅ ATUALIZAR allPicks PRIMEIRO (antes de criar nova referência)
                    const oldChampionId = pickAction.championId;
                    const currentAllPicks = [...(currentSession.teams[team].allPicks || [])];
                    const pickIndex = currentAllPicks.findIndex((id: string) =>
                      parseInt(id) === parseInt(oldChampionId)
                    );
                    if (pickIndex !== -1) {
                      // ✅ Substituir championId antigo pelo novo
                      currentAllPicks[pickIndex] = championId.toString();
                    } else {
                      // ✅ Se não encontrou, adicionar novo championId
                      currentAllPicks.push(championId.toString());
                    }

                    // ✅ Criar NOVA referência completa para teams com actions e allPicks atualizados
                    const updatedActions = [...player.actions];
                    updatedActions[pickActionIndex] = {
                      ...pickAction,
                      championId: championId.toString(),
                      championName: champion.name
                    };

                    const updatedPlayers = [...currentSession.teams[team].players];
                    const playerIndex = updatedPlayers.findIndex((p: any) => {
                      const normalizedPlayerId = normalizePlayerId(p);
                      return normalizedPlayerId === playerId || p.summonerName === playerId || p.name === playerId;
                    });
                    if (playerIndex !== -1) {
                      updatedPlayers[playerIndex] = {
                        ...updatedPlayers[playerIndex],
                        actions: updatedActions
                      };
                      console.log('✅ [changePlayerPick] Player atualizado:', {
                        playerIndex: playerIndex,
                        playerName: updatedPlayers[playerIndex].summonerName || updatedPlayers[playerIndex].name,
                        newChampionId: updatedActions[pickActionIndex].championId,
                        newChampionName: updatedActions[pickActionIndex].championName
                      });
                    } else {
                      console.warn('⚠️ [changePlayerPick] Player não encontrado no array updatedPlayers!', {
                        searchPlayerId: playerId,
                        availablePlayers: updatedPlayers.map(p => ({
                          summonerName: p.summonerName,
                          name: p.name,
                          gameName: p.gameName,
                          tagLine: p.tagLine
                        }))
                      });
                    }

                    updatedTeams = {
                      ...currentSession.teams,
                      [team]: {
                        ...currentSession.teams[team],
                        players: updatedPlayers,
                        allPicks: currentAllPicks
                      }
                    };
                  }
                }
              }
            }

            // ✅ CRÍTICO: Criar NOVA referência de session para disparar ngOnChanges no modal (OnPush)
            // Importante: criar uma referência completamente nova para garantir detecção de mudança
            // ✅ CORREÇÃO: Criar uma referência PROFUNDA nova, incluindo todos os objetos aninhados
            // ✅ CRÍTICO: Criar nova referência PROFUNDA incluindo TODOS os objetos aninhados da estrutura teams
            const newSession = {
              ...currentSession,
              phases: currentSession.phases.map((phase: any, idx: number) =>
                idx === actionIndex
                  ? { ...phase, champion: { ...phase.champion }, championId: championId.toString() }
                  : { ...phase, champion: phase.champion ? { ...phase.champion } : undefined }
              ), // ✅ Nova referência do array com phase atualizada
              teams: updatedTeams, // ✅ Nova referência completa de teams (já criada acima)
              // ✅ CRÍTICO: Garantir que todos os objetos aninhados são novos também
              blueTeam: currentSession.blueTeam ? [...currentSession.blueTeam] : currentSession.blueTeam,
              redTeam: currentSession.redTeam ? [...currentSession.redTeam] : currentSession.redTeam,
              // ✅ CRÍTICO: Adicionar campo temporário para forçar mudança de referência
              _lastUpdate: Date.now()
            };

            // ✅ SIGNALS: Atribuir nova referência usando .set()
            this.session.set(newSession);

            // ✅ Remover campo temporário (para não poluir)
            delete (newSession as any)._lastUpdate;

            logDraft('✅ [changePlayerPick] Session atualizada com nova referência profunda');

            // ✅ SIGNALS: Obter session atualizada para log
            const updatedSession = this.session();
            console.log('✅ [changePlayerPick] Session atualizada:', {
              hasTeams: !!updatedSession.teams,
              blueTeamPicks: updatedSession.teams?.blue?.allPicks,
              redTeamPicks: updatedSession.teams?.red?.allPicks,
              modalVisible: this.showConfirmationModal()
            });
          }
        }
      }

      // ✅ SIGNALS: Resetar modo de edição com .set()
      this.isEditingMode.set(false);
      this.currentEditingPlayer.set(null);

      // ✅ SIGNALS: Fechar modal de campeão PRIMEIRO
      this.showChampionModal.set(false);

      // ✅ CRÍTICO: FORÇAR DETECÇÃO DE MUDANÇAS para propagar a nova session para o modal filho
      // Isso garante que o @Input [session] do modal recebe a nova referência ANTES de reabrir
      this.cdr.markForCheck();
      this.cdr.detectChanges();

      console.log('✅ [changePlayerPick] Session propagada - aguardando tick para garantir propagação');

      // ✅ CRÍTICO: Aguardar um micro-tick para garantir que a nova session foi propagada para o modal
      setTimeout(() => {
        // ✅ AGORA sim invalidar cache (modal já tem session atualizada via @Input)
        const confirmationModalRef = this.confirmationModal();
        if (confirmationModalRef) {
          try {
            console.log('🔄 [changePlayerPick] Invalidando cache do modal (session já atualizada via @Input)');
            if (typeof (confirmationModalRef as any).forceRefresh === 'function') {
              (confirmationModalRef as any).forceRefresh();
              console.log('✅ [changePlayerPick] Cache invalidado - dados recalculados com session nova');
              logDraft('✅ [changePlayerPick] Cache invalidado após propagação da session');
            }
          } catch (e) {
            console.warn('⚠️ [changePlayerPick] Erro ao invalidar cache:', e);
          }
        }

        // ✅ CRÍTICO: Aguardar mais um micro-tick para garantir que forceRefresh completou
        setTimeout(() => {
          // ✅ SIGNALS: AGORA abrir o modal (que já tem dados corretos)
          this.showConfirmationModal.set(true);

          // ✅ Forçar detecção de mudanças final
          this.cdr.markForCheck();
          this.cdr.detectChanges();

          console.log('✅ [changePlayerPick] Modal de confirmação aberto com dados PRÉ-CARREGADOS');
          logDraft('✅ [changePlayerPick] Modal aberto com session atualizada e cache recalculado');
          saveLogToRoot(`✅ [changePlayerPick] Modal aberto com dados corretos`);
        }, 0);
      }, 0);

      // ✅ CRÍTICO: WebSocket também enviará draft_updated, mas já atualizamos localmente
    } catch (error) {
      logDraft('❌ [changePlayerPick] Erro ao alterar pick:', error);
      saveLogToRoot(`❌ [changePlayerPick] Erro: ${JSON.stringify(error)}`);
    }
  }

  // ✅ NOVO: Método para atualizar pick específico de um jogador
  async updatePlayerPick(playerId: string, champion: any): Promise<void> {
    console.log('🔄 [updatePlayerPick] === ATUALIZANDO PICK ===');
    console.log(`🔄 [updatePlayerPick] Atualizando pick de ${playerId} para ${champion.name}`);
    logDraft('🔄 [updatePlayerPick] === ATUALIZANDO PICK ===');

    try {
      console.log('✅ [updatePlayerPick] Dentro do try block');

      // ✅ SIGNALS: Obter valor atual do matchId
      const currentMatchId = this.matchId();
      if (!currentMatchId) {
        console.error('❌ [updatePlayerPick] matchId não disponível!');
        throw new Error('matchId não disponível');
      }
      console.log(`✅ [updatePlayerPick] matchId: ${currentMatchId}`);

      // ✅ SIGNALS: Obter valor atual do currentEditingPlayer
      const editingPlayer = this.currentEditingPlayer();
      if (!editingPlayer) {
        console.error('❌ [updatePlayerPick] currentEditingPlayer não disponível!');
        throw new Error('currentEditingPlayer não disponível');
      }
      console.log(`✅ [updatePlayerPick] currentEditingPlayer: ${JSON.stringify(editingPlayer)}`);

      // ✅ DEBUG: Mostrar estrutura completa do champion
      console.log(`🔍 [updatePlayerPick] Champion completo: ${JSON.stringify(champion, null, 2)}`);
      console.log(`🔍 [updatePlayerPick] champion.id: ${champion.id}`);
      console.log(`🔍 [updatePlayerPick] champion.key: ${champion.key}`);
      console.log(`🔍 [updatePlayerPick] champion.name: ${champion.name}`);

      // ✅ SIMPLIFICADO: Usar o playerId que vem do modal (já é o summonerName correto)
      console.log(`🔧 [updatePlayerPick] Usando playerId do modal: ${playerId}`);

      // ✅ CRÍTICO: Usar champion.key (que é o ID numérico como string)
      const championId = champion.key || champion.id;
      console.log(`🔍 [updatePlayerPick] championId final: ${championId}`);

      // ✅ SIGNALS: Usar currentMatchId (valor do signal) ao invés de this.matchId (função)
      const fullUrl = `${this.baseUrl}/draft/${currentMatchId}/changePick`;
      const requestBody = {
        playerId: playerId,
        championId: Number(championId),
        confirmed: true
      };
      console.log(`🔍 [updatePlayerPick] baseUrl: ${this.baseUrl}`);
      console.log(`🔍 [updatePlayerPick] URL completa: ${fullUrl}`);
      console.log(`🔍 [updatePlayerPick] Request body: ${JSON.stringify(requestBody, null, 2)}`);

      console.log('📤 [updatePlayerPick] Enviando requisição HTTP...');
      console.log('📤 [updatePlayerPick] ⏰ TIMESTAMP ANTES DA REQUISIÇÃO:', Date.now());

      const response = await firstValueFrom(this.http.post(fullUrl, requestBody, {
        headers: this.apiService.getAuthenticatedHeaders()
      }));

      console.log('✅✅✅ [updatePlayerPick] RESPOSTA RECEBIDA DO BACKEND!');
      console.log('✅ [updatePlayerPick] ⏰ TIMESTAMP APÓS RESPOSTA:', Date.now());
      console.log('✅ [updatePlayerPick] Resposta completa:', JSON.stringify(response, null, 2));
      console.log('✅ [updatePlayerPick] Status HTTP: 200 (sucesso)');

      logDraft('✅ [updatePlayerPick] Pick atualizado com sucesso:', response);

      // ✅ SIGNALS: Capturar session atual para atualização local
      const currentSession = this.session();

      // ✅ CRÍTICO: Atualizar session LOCAL com o novo campeão ANTES de reabrir modal
      if (currentSession && currentSession.phases) {
        // Encontrar a phase do jogador que foi editado
        let phaseIndex = -1;
        for (let i = 0; i < currentSession.phases.length; i++) {
          const phase = currentSession.phases[i];
          if (phase.action === 'pick' &&
            (phase.playerId === playerId ||
              phase.playerName === playerId ||
              phase.summonerName === playerId)) {
            phaseIndex = i;
            break;
          }
        }

        if (phaseIndex >= 0) {
          console.log('✅ [updatePlayerPick] Encontrada phase do jogador no índice:', phaseIndex);

          // Atualizar a phase com o novo campeão
          const updatedPhases = [...currentSession.phases];
          updatedPhases[phaseIndex] = {
            ...updatedPhases[phaseIndex],
            championId: Number(championId).toString(),
            champion: champion,
            championName: champion.name
          };

          // Atualizar também na estrutura teams
          let updatedTeams = currentSession.teams;
          if (currentSession.teams) {
            const phase = currentSession.phases[phaseIndex];
            const team = phase.team === 1 ? 'blue' : 'red';

            if (currentSession.teams[team]?.players) {
              const players = [...currentSession.teams[team].players];
              const playerIndex = players.findIndex(p =>
                p.summonerName === playerId ||
                p.name === playerId ||
                (p.gameName && p.tagLine && `${p.gameName}#${p.tagLine}` === playerId)
              );

              if (playerIndex >= 0) {
                const player = players[playerIndex];
                const updatedActions = player.actions?.map((action: any) => {
                  if (action.type === 'pick' && action.status === 'completed') {
                    return {
                      ...action,
                      championId: Number(championId).toString(),
                      championName: champion.name
                    };
                  }
                  return action;
                }) || [];

                players[playerIndex] = {
                  ...player,
                  actions: updatedActions
                };

                // ✅ CRÍTICO: Reconstruir allPicks a partir das actions de TODOS os players
                // Isso garante que allPicks sempre reflita o estado atual dos picks
                const updatedAllPicks: string[] = [];
                for (const p of players) {
                  const pickAction = p.actions?.find((a: any) =>
                    a.type === 'pick' && a.status === 'completed'
                  );
                  if (pickAction && pickAction.championId) {
                    updatedAllPicks.push(pickAction.championId);
                  }
                }

                console.log(`✅ [updatePlayerPick] allPicks reconstruído para ${team} team:`, updatedAllPicks);

                updatedTeams = {
                  ...currentSession.teams,
                  [team]: {
                    ...currentSession.teams[team],
                    players: players,
                    allPicks: updatedAllPicks // ✅ CRÍTICO: Atualizar allPicks!
                  }
                };
              }
            }
          }

          // ✅ SIGNALS: CRÍTICO - Criar nova referência da session para disparar ngOnChanges no modal
          // Isso garante que o Angular detecte a mudança com OnPush
          const updatedSession = {
            ...currentSession,
            phases: updatedPhases,
            teams: updatedTeams
          };
          this.session.set(updatedSession);

          console.log('✅ [updatePlayerPick] Session atualizada localmente com novo campeão:', champion.name);
          console.log('✅ [updatePlayerPick] Session completa:', {
            hasTeams: !!updatedSession.teams,
            bluePlayersCount: updatedSession.teams?.blue?.players?.length || 0,
            redPlayersCount: updatedSession.teams?.red?.players?.length || 0,
            bluePicksCount: updatedSession.teams?.blue?.allPicks?.length || 0,
            redPicksCount: updatedSession.teams?.red?.allPicks?.length || 0
          });
          logDraft('✅ [updatePlayerPick] Session atualizada:', updatedSession);
        }
      }

      // ✅ SIGNALS: Resetar modo de edição com .set()
      this.isEditingMode.set(false);
      this.currentEditingPlayer.set(null);
      this.showChampionModal.set(false);

      // ✅ CRÍTICO: Forçar detecção de mudanças para propagar session atualizada AO MODAL
      this.cdr.markForCheck();
      this.cdr.detectChanges();

      console.log('🔄 [updatePlayerPick] Aguardando propagação da session para o modal...');
      console.log('🔄 [updatePlayerPick] Session signal atualizado com novas referências');

      const currentSessionAfterUpdate = this.session();
      console.log('🔄 [updatePlayerPick] Session atual:', {
        hasPhases: !!currentSessionAfterUpdate?.phases,
        phasesCount: currentSessionAfterUpdate?.phases?.length,
        hasTeams: !!currentSessionAfterUpdate?.teams,
        blueAllPicks: currentSessionAfterUpdate?.teams?.blue?.allPicks,
        redAllPicks: currentSessionAfterUpdate?.teams?.red?.allPicks
      });

      // ✅ CRÍTICO: Aumentar timeout para garantir que Angular processe TODAS as mudanças
      // O modal precisa receber a session atualizada ANTES de reabrir
      setTimeout(() => {
        console.log('✅ [updatePlayerPick] Reabrindo modal de confirmação');
        console.log('✅ [updatePlayerPick] Verificando session antes de reabrir:');
        console.log('   - Session signal:', this.session());
        console.log('   - Session.teams.blue.allPicks:', this.session()?.teams?.blue?.allPicks);
        console.log('   - Session.teams.red.allPicks:', this.session()?.teams?.red?.allPicks);

        this.showConfirmationModal.set(true);
        this.cdr.markForCheck();
        this.cdr.detectChanges();

        console.log(`✅ [updatePlayerPick] Modal reaberto - ngOnChanges do modal DEVE ter detectado session atualizada`);
      }, 200); // ✅ AUMENTADO para 200ms para garantir propagação completa
    } catch (error) {
      console.error('❌ [updatePlayerPick] ERRO:', error);
      console.error(`❌ [updatePlayerPick] Erro detalhado: ${JSON.stringify(error, null, 2)}`);
      console.error(`❌ [updatePlayerPick] Erro string: ${String(error)}`);
      if (error instanceof Error) {
        console.error(`❌ [updatePlayerPick] Error.message: ${error.message}`);
        console.error(`❌ [updatePlayerPick] Error.stack: ${error.stack}`);
      }
      logDraft('❌ [updatePlayerPick] Erro:', error);
      throw error;
    }
  }

  // ✅ MÉTODOS DE TIMER E TIMEOUT
  updateTimerFromBackend(data: any): void {
    console.log('⏰ [updateTimerFromBackend] Chamado com:', data);

    // ✅ CORREÇÃO: Backend é a ÚNICA fonte de verdade para o timer
    if (!data || typeof data.timeRemaining !== 'number') {
      console.warn('⚠️ [updateTimerFromBackend] Dados inválidos:', data);
      saveLogToRoot(`⚠️ [updateTimerFromBackend] Dados inválidos: ${JSON.stringify(data)}`);
      return;
    }

    // ✅ CORREÇÃO: Sempre usar o valor do backend
    const oldTimeRemaining = this.timeRemaining;
    this.timeRemaining = data.timeRemaining;

    console.log(`⏰ [updateTimerFromBackend] Timer: ${oldTimeRemaining}s → ${data.timeRemaining}s`);
    console.log(`⏰ [updateTimerFromBackend] Modal visível: ${this.showChampionModal}`);
    saveLogToRoot(`⏰ [updateTimerFromBackend] Timer atualizado: ${oldTimeRemaining}s → ${data.timeRemaining}s`);
    logDraft(`⏰ [updateTimerFromBackend] Timer do backend: ${data.timeRemaining}s`);

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();

    // ✅ CORREÇÃO: Verificar se timer expirou
    if (data.timeRemaining <= 0) {
      console.warn(`⏰ [updateTimerFromBackend] Timer expirou!`);
      saveLogToRoot(`⏰ [updateTimerFromBackend] Timer expirou (${data.timeRemaining}s)`);
      logDraft(`⏰ [updateTimerFromBackend] Timer expirou - aguardando backend`);
    }
  }

  handleDraftTimeout(data: any): void {
    logDraft('⏰ [DraftPickBan] === HANDLE DRAFT TIMEOUT ===');

    if (data.matchId && this.matchId && data.matchId !== this.matchId) {
      logDraft('⚠️ [DraftPickBan] Timeout para matchId diferente:', data.matchId, 'vs', this.matchId);
      return;
    }

    const currentPlayerValue = this.currentPlayer();
    const isTimeoutForCurrentPlayer = data.playerId && currentPlayerValue &&
      (data.playerId === currentPlayerValue.displayName ||
        data.playerId === currentPlayerValue.summonerName ||
        data.playerId === currentPlayerValue.name);

    if (isTimeoutForCurrentPlayer) {
      logDraft('⏰ [DraftPickBan] Timeout para o jogador atual, fechando modais');
      this.showChampionModal.set(false);
      this.showConfirmationModal.set(false);
      this.isWaitingBackend.set(false);
    }

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
    logDraft('⏰ [DraftPickBan] Timeout processado com sucesso');
  }

  // ✅ MÉTODOS AUXILIARES

  // ✅ NOVA ESTRUTURA HIERÁRQUICA: Métodos helper para acessar dados

  /**
   * Obtém o time azul da estrutura hierárquica ou fallback para flat
   */
  getBlueTeam(): any[] {
    const currentSession = this.session();
    if (currentSession?.teams?.blue?.players) {
      return currentSession.teams.blue.players;
    }
    return currentSession?.blueTeam || [];
  }

  /**
   * Obtém o time vermelho da estrutura hierárquica ou fallback para flat
   */
  getRedTeam(): any[] {
    const currentSession = this.session();
    if (currentSession?.teams?.red?.players) {
      return currentSession.teams.red.players;
    }
    return currentSession?.redTeam || [];
  }

  /**
   * Obtém todas as ações (bans/picks) de um jogador específico
   */
  getPlayerActions(playerName: string, teamColor: 'blue' | 'red'): any[] {
    const currentSession = this.session();
    if (currentSession?.teams?.[teamColor]?.players) {
      const player = currentSession.teams[teamColor].players.find(
        (p: any) => p.summonerName === playerName
      );
      return player?.actions || [];
    }
    // Fallback: buscar na estrutura flat
    return currentSession?.phases?.filter((action: any) => action.byPlayer === playerName) || [];
  }

  /**
   * Obtém apenas os bans de um jogador
   */
  getPlayerBans(playerName: string, teamColor: 'blue' | 'red'): any[] {
    const currentSession = this.session();
    if (currentSession?.teams?.[teamColor]?.players) {
      const player = currentSession.teams[teamColor].players.find(
        (p: any) => p.summonerName === playerName
      );
      return player?.bans || [];
    }
    // Fallback: buscar na estrutura flat
    return currentSession?.phases?.filter((action: any) =>
      action.byPlayer === playerName && action.type === 'ban'
    ) || [];
  }

  /**
   * Obtém apenas os picks de um jogador
   */
  getPlayerPicks(playerName: string, teamColor: 'blue' | 'red'): any[] {
    const currentSession = this.session();
    if (currentSession?.teams?.[teamColor]?.players) {
      const player = currentSession.teams[teamColor].players.find(
        (p: any) => p.summonerName === playerName
      );
      return player?.picks || [];
    }
    // Fallback: buscar na estrutura flat
    return currentSession?.phases?.filter((action: any) =>
      action.byPlayer === playerName && action.type === 'pick'
    ) || [];
  }

  /**
   * Obtém todos os bans de um time
   */
  getTeamBans(teamColor: 'blue' | 'red'): any[] {
    const currentSession = this.session();
    // ✅ Retornar objetos de campeão com image como URL string (igual aos picks)
    if (currentSession?.teams?.[teamColor]?.allBans) {
      const bans = currentSession.teams[teamColor].allBans
        .filter((championId: string) => championId !== 'SKIPPED'); // ✅ Filtrar bans pulados
      return bans.map((championId: string) => {
        const parsedId = parseInt(championId, 10);
        if (isNaN(parsedId)) {
          console.warn('⚠️ [getTeamBans] ChampionId inválido:', championId);
          return null;
        }
        const champion = this.getChampionFromCache(parsedId);
        if (champion) {
          // ✅ CORREÇÃO: Retornar com image como string URL (igual findPickInActions)
          return {
            id: champion.key,
            name: champion.name,
            image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
          };
        }
        // Fallback: retornar objeto básico se não encontrar no cache
        return {
          id: championId,
          name: `Champion ${championId}`,
          image: `${this.dataDragon.baseUrl}/img/champion/Unknown.png`
        };
      }).filter((c: any) => c !== null);
    }

    // Fallback: buscar na estrutura flat
    const teamNumber = teamColor === 'blue' ? 1 : 2;
    const championIds = currentSession?.phases
      ?.filter((action: any) => action.type === 'ban' && action.team === teamNumber && action.championId)
      ?.map((action: any) => action.championId) || [];

    // Converter IDs em objetos de campeão com image como URL string
    return championIds.map((championId: string) => {
      const champion = this.getChampionFromCache(parseInt(championId, 10));
      if (champion) {
        return {
          id: champion.key,
          name: champion.name,
          image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
        };
      }
      return {
        id: championId,
        name: `Champion ${championId}`,
        image: `${this.dataDragon.baseUrl}/img/champion/Unknown.png`
      };
    });
  }

  /**
   * Obtém todos os picks de um time (como objetos de campeão)
   */
  getTeamPicks(teamColor: 'blue' | 'red'): any[] {
    const currentSession = this.session();
    // ✅ Retornar objetos de campeão com image como URL string (igual aos bans)
    if (currentSession?.teams?.[teamColor]?.allPicks) {
      const picks = currentSession.teams[teamColor].allPicks
        .filter((championId: string) => championId !== 'SKIPPED'); // ✅ Filtrar picks pulados
      return picks.map((championId: string) => {
        const parsedId = parseInt(championId, 10);
        if (isNaN(parsedId)) {
          console.warn('⚠️ [getTeamPicks] ChampionId inválido:', championId);
          return null;
        }
        const champion = this.getChampionFromCache(parsedId);
        if (champion) {
          // ✅ CORREÇÃO: Retornar com image como string URL (igual findPickInActions)
          return {
            id: champion.key,
            name: champion.name,
            image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
          };
        }
        // Fallback: retornar objeto básico se não encontrar no cache
        return {
          id: championId,
          name: `Champion ${championId}`,
          image: `${this.dataDragon.baseUrl}/img/champion/Unknown.png`
        };
      }).filter((c: any) => c !== null);
    }

    // Fallback: buscar na estrutura flat
    const teamNumber = teamColor === 'blue' ? 1 : 2;
    const championIds = currentSession?.phases
      ?.filter((action: any) => action.type === 'pick' && action.team === teamNumber && action.championId)
      ?.map((action: any) => action.championId) || [];

    // Converter IDs em objetos de campeão com image como URL string
    return championIds.map((championId: string) => {
      const champion = this.getChampionFromCache(parseInt(championId, 10));
      if (champion) {
        return {
          id: champion.key,
          name: champion.name,
          image: `${this.dataDragon.baseUrl}/img/champion/${champion.id}.png`
        };
      }
      return {
        id: championId,
        name: `Champion ${championId}`,
        image: `${this.dataDragon.baseUrl}/img/champion/Unknown.png`
      };
    });
  }

  /**
   * Obtém a fase atual do draft (ban1, pick1, ban2, pick2)
   */
  getCurrentPhase(): string {
    const currentSession = this.session();
    return currentSession?.currentPhase || 'ban1';
  }

  /**
   * Obtém o time atual da ação (blue/red)
   */
  getCurrentTeam(): string {
    const currentSession = this.session();
    return currentSession?.currentTeam || 'blue';
  }

  /**
   * Obtém o tipo da ação atual (ban/pick)
   */
  getCurrentActionType(): string {
    const currentSession = this.session();
    return currentSession?.currentActionType || 'ban';
  }

  private isBlueTeam(team: any): boolean {
    if (team === 1) return true;
    if (typeof team === 'string') {
      return ['blue', 'Blue', 'BLUE', 'team1'].includes(team);
    }
    return false;
  }

  isPlayerAutofill(player: any): boolean {
    return player.isAutofill === true;
  }

  getLaneDisplayWithAutofill(player: any): string {
    const lane = this.getLaneDisplayName(player.lane || player.assignedLane);
    const autofillText = this.isPlayerAutofill(player) ? ' (Autofill)' : '';
    return lane + autofillText;
  }

  getAutofillClass(player: any): string {
    return this.isPlayerAutofill(player) ? 'autofill-player' : '';
  }

  trackByPlayer(index: number, player: any): string {
    return player.summonerName || player.name || index.toString();
  }

  trackByany(index: number, champion: any): string {
    return champion.id.toString() || champion.key || index.toString();
  }

  // ✅ NOVO: Método para receber ações do draft do backend
  handleDraftAction(data: any): void {
    logDraft('🔄 [DraftPickBan] === HANDLE DRAFT ACTION ===');
    logDraft('🔄 [DraftPickBan] Dados da ação:', data);

    // Atualizar dados da sessão com informações do backend
    if (data.currentAction !== undefined) {
      const currentSession = this.session();
      this.session.set({
        ...currentSession,
        currentAction: data.currentAction,
        lastAction: data.lastAction,
        // ✅ CRÍTICO: Preservar estrutura teams
        teams: currentSession?.teams
      });
    }

    // Atualizar interface
    this.updateDraftState();
    this.updateInterfaceState();
    this.checkIfMyTurn();

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateDraftState e updateInterfaceState já chamam markForCheck)
    this.cdr.markForCheck();
    logDraft('🔄 [DraftPickBan] Ação do draft processada com sucesso');
  }

  // ✅ NOVO: Método para receber mudanças de jogador do backend
  handlePlayerChange(data: any): void {
    logDraft('🔄 [DraftPickBan] === HANDLE PLAYER CHANGE ===');
    logDraft('🔄 [DraftPickBan] Dados da mudança de jogador:', data);

    // Atualizar currentAction da sessão
    if (data.currentAction !== undefined) {
      const currentSession = this.session();
      this.session.set({
        ...currentSession,
        currentAction: data.currentAction,
        // ✅ CRÍTICO: Preservar estrutura teams
        teams: currentSession?.teams
      });
    }

    // Atualizar interface
    this.updateDraftState();
    this.updateInterfaceState();
    this.checkIfMyTurn();

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateDraftState e updateInterfaceState já chamam markForCheck)
    this.cdr.markForCheck();
    logDraft('🔄 [DraftPickBan] Mudança de jogador processada com sucesso');
  }

  // ✅ NOVO: Método para receber sincronização de dados do draft do backend
  handleDraftDataSync(data: any): void {
    logDraft('🔄 [DraftPickBan] === HANDLE DRAFT DATA SYNC ===');
    logDraft('🔄 [DraftPickBan] Dados da sincronização:', data);
    saveLogToRoot(`🔄 [handleDraftDataSync] Dados recebidos: ${JSON.stringify(data)}`);

    // ✅ NOVO: Log detalhado do currentAction antes da atualização
    const currentSession = this.session();
    const oldCurrentAction = currentSession?.currentAction || 0;
    saveLogToRoot(`🔄 [handleDraftDataSync] currentAction ANTES: ${oldCurrentAction}`);

    // Atualizar dados da sessão com informações sincronizadas
    if (data.pickBanData) {
      const pickBanData = typeof data.pickBanData === 'string'
        ? JSON.parse(data.pickBanData)
        : data.pickBanData;

      // ✅ NOVO: Log detalhado dos dados do backend
      saveLogToRoot(`🔄 [handleDraftDataSync] Backend totalActions: ${data.totalActions}`);
      saveLogToRoot(`🔄 [handleDraftDataSync] Backend currentAction: ${data.currentAction}`);
      saveLogToRoot(`🔄 [handleDraftDataSync] Backend actions.length: ${pickBanData.actions?.length || 0}`);

      this.session.set({
        ...currentSession,
        blueTeam: pickBanData.team1 || currentSession.blueTeam || [],
        redTeam: pickBanData.team2 || currentSession.redTeam || [],
        phases: pickBanData.phases || currentSession.phases || [],
        currentAction: data.currentAction || 0, // ✅ CORREÇÃO: Usar currentAction do backend
        phase: pickBanData.phase || currentSession.phase || 'bans',
        actions: pickBanData.actions || currentSession.actions || [],
        team1Picks: pickBanData.team1Picks || currentSession.team1Picks || [],
        team1Bans: pickBanData.team1Bans || currentSession.team1Bans || [],
        team2Picks: pickBanData.team2Picks || currentSession.team2Picks || [],
        team2Bans: pickBanData.team2Bans || currentSession.team2Bans || [],
        totalActions: data.totalActions,
        totalPicks: data.totalPicks,
        totalBans: data.totalBans,
        team1Stats: data.team1Stats,
        team2Stats: data.team2Stats,
        lastAction: data.lastAction,
        lastSyncTime: Date.now(),
        // ✅ CRÍTICO: Preservar estrutura teams do backend
        teams: pickBanData.teams || currentSession?.teams
      });
    }

    // ✅ NOVO: Log detalhado do currentAction após a atualização
    const updatedSession = this.session();
    const newCurrentAction = updatedSession?.currentAction || 0;
    saveLogToRoot(`🔄 [handleDraftDataSync] currentAction DEPOIS: ${newCurrentAction}`);
    saveLogToRoot(`🔄 [handleDraftDataSync] Mudança: ${oldCurrentAction} → ${newCurrentAction}`);

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush após atualizar session
    this.cdr.markForCheck();

    // Atualizar interface
    this.updateDraftState();
    this.updateInterfaceState();
    this.checkIfMyTurn();

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush (updateDraftState e updateInterfaceState já chamam markForCheck)
    this.cdr.markForCheck();
    logDraft('🔄 [DraftPickBan] Sincronização de dados processada com sucesso');
    saveLogToRoot(`✅ [handleDraftDataSync] Sincronização concluída`);
  }

  /**
   * ✅ NOVO: Retorna o texto do badge de lane
   */
  getLaneBadgeText(laneBadge: string): string {
    switch (laneBadge) {
      case 'primary': return '1ª Lane';
      case 'secondary': return '2ª Lane';
      case 'autofill': return 'Auto-fill';
      default: return '';
    }
  }

  /**
   * ✅ NOVO: Abre o modal de ajuda para exibir estatísticas do jogador
   */
  openPlayerHelpModal(player: any): void {
    logDraft('[DraftPickBan] Abrindo modal de ajuda para jogador:', player);

    // ✅ CORREÇÃO: Usar .set() para signals ao invés de atribuição direta
    // Determinar summonerName correto
    const summonerName = player.summonerName || `${player.gameName}#${player.tagLine}`;
    this.selectedPlayerForHelp.set(summonerName);

    // Determinar nome para exibição
    const displayName = player.name || player.gameName || player.summonerName || 'Jogador';
    this.selectedPlayerNameForHelp.set(displayName);

    this.showPlayerHelpModal.set(true);

    saveLogToRoot(`📊 [openPlayerHelpModal] Modal aberto para: ${displayName} (${summonerName})`);

    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  /**
   * ✅ NOVO: Fecha o modal de ajuda do jogador
   */
  closePlayerHelpModal(): void {
    logDraft('[DraftPickBan] Fechando modal de ajuda');
    this.showPlayerHelpModal.set(false);
    saveLogToRoot(`📊 [closePlayerHelpModal] Modal fechado`);
    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  /**
   * ✅ NOVO: Abre o modal de espectadores
   */
  openSpectatorsModal(): void {
    const currentSession = this.session();
    console.log('👥 [openSpectatorsModal] Iniciando abertura do modal');
    console.log('📦 [openSpectatorsModal] session completo:', JSON.stringify(currentSession, null, 2));
    console.log('🔑 [openSpectatorsModal] session?.matchId:', currentSession?.matchId);
    console.log('🔑 [openSpectatorsModal] session?.id:', (currentSession as any)?.id);
    console.log('🔑 [openSpectatorsModal] session?.data?.matchId:', (currentSession as any)?.data?.matchId);
    console.log('🗝️ [openSpectatorsModal] Todas as keys:', currentSession ? Object.keys(currentSession) : 'session é null/undefined');

    logDraft('[DraftPickBan] Abrindo modal de espectadores');
    this.showSpectatorsModal.set(true);
    saveLogToRoot(`👥 [openSpectatorsModal] Modal de espectadores aberto`);
    console.log('✅ [openSpectatorsModal] Modal marcado como visível');
    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  /**
   * ✅ NOVO: Fecha o modal de espectadores
   */
  closeSpectatorsModal(): void {
    logDraft('[DraftPickBan] Fechando modal de espectadores');
    this.showSpectatorsModal.set(false);
    saveLogToRoot(`👥 [closeSpectatorsModal] Modal de espectadores fechado`);
    // ✅ CRÍTICO: Forçar detecção de mudanças para OnPush
    this.cdr.markForCheck();
  }

  /**
   * ✅ CORREÇÃO: Iniciar interval para forçar atualização do timer a cada segundo
   */
  private startTimerUpdateInterval(): void {
    // Limpar interval existente se houver
    this.stopTimerUpdateInterval();

    // Criar novo interval que força detecção de mudanças a cada 1 segundo
    this.timerUpdateInterval = setInterval(() => {
      // ✅ CRÍTICO: Usar markForCheck() para OnPush (timer é atualizado via WebSocket)
      this.cdr.markForCheck();
    }, 1000); // A cada 1 segundo

    console.log('⏰ [startTimerUpdateInterval] Interval do timer iniciado');
  }

  /**
   * ✅ CORREÇÃO: Parar interval de atualização do timer
   */
  private stopTimerUpdateInterval(): void {
    if (this.timerUpdateInterval) {
      clearInterval(this.timerUpdateInterval);
      this.timerUpdateInterval = null;
      console.log('⏰ [stopTimerUpdateInterval] Interval do timer parado');
    }
  }

  /**
   * ✅ TIMER: Pega timer de matchData (atualizado via WebSocket)
   */
  getDraftTimer(): number {
    const currentMatchData = this.matchData();
    // ✅ Lê de matchData.timeRemaining (atualizado pelo app.ts via draft_update)
    return currentMatchData?.timeRemaining !== undefined ? currentMatchData.timeRemaining : 30;
  }

  /**
   * ✅ NOVO: Tocar som de draft
   */
  private playDraftSound(): void {
    try {
      this.audioService.playDraftMusic();
    } catch (error) {
      console.error('❌ [DraftPickBan] Erro ao tocar áudio via AudioService:', error);
    }
  }

  /**
   * ✅ NOVO: Parar som do draft
   */
  private stopDraftSound(): void {
    try {
      this.audioService.stopDraftMusic();
    } catch (error) {
      console.error('❌ [DraftPickBan] Erro ao parar áudio via AudioService:', error);
    }
  }

  /**
   * ✅ NOVO: Limpar completamente a instância global de áudio
   */
  private clearGlobalDraftAudio(): void {
    try {
      // Parar a música do draft via AudioService
      this.audioService.stopDraftMusic();
      // Sincronizar estado local com AudioService
      this.isSoundMuted.set(this.audioService.isDraftMuted());
      console.log('🔇 [DraftPickBan] Instância de áudio limpa via AudioService (mute preservado:', this.isSoundMuted(), ')');
    } catch (error) {
      console.error('❌ [DraftPickBan] Erro ao limpar áudio via AudioService:', error);
    }
  }

  /**
   * ✅ NOVO: Toggle mute do som do draft
   */
  toggleDraftSound(): void {
    console.log('[DraftPickBan] 🔊 Toggle mute');
    this.audioService.toggleDraftMute();
    this.isSoundMuted.set(this.audioService.isDraftMuted());
    this.cdr.markForCheck();
  }
}
