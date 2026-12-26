import { fullName, sameName, nameKey } from '../../utils/names';
import { Component, inject, input, output, OnInit, OnDestroy, OnChanges, SimpleChanges, ChangeDetectionStrategy, ChangeDetectorRef, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService, ADMIN_UNKNOWN } from '../../services/api';
import { championFromActions, ChampionService } from '../../services/champion.service';
import { interval, timer, from, Subscription, Observable, of, firstValueFrom, EMPTY, Subject } from 'rxjs';
import { shareReplay, exhaustMap, catchError, takeUntil, retry } from 'rxjs/operators';
import { REPORT_EVERY_MS, reportAfterLeaving, reportFinishedGame } from '../../services/game-report';
import { historyProblem, NO_CUSTOM_GAME, recentCustomGames } from '../../services/lol-history';
import { ProfileIconService } from '../../services/profile-icon.service';
import { BotService } from '../../services/bot.service';
import { WinnerConfirmationModalComponent } from '../winner-confirmation-modal/winner-confirmation-modal.component';
import { SpectatorsModalComponent } from '../spectators-modal/spectators-modal.component';
import { ElectronEventsService } from '../../services/electron-events.service';
import { ConfirmService } from '../confirm-dialog/confirm-dialog';

type TeamColor = 'blue' | 'red';
type DecisionChoice = TeamColor | 'cancel';

/** Placar dos votos à mão, como o servidor manda (P24h). `revision` só cresce. */
interface DecisionVotes extends Record<DecisionChoice, { votes: number; voters: string[] }> {
  required: number;
  revision: number;
}

interface GameData {
  sessionId: string;
  gameId: string;
  team1: any[];
  team2: any[];
  startTime: Date;
  pickBanData: any;
  isCustomGame: boolean;
  id?: number; // ✅ ID da partida (pode vir como 'id')
  matchId?: number; // ✅ ID da partida (pode vir como 'matchId')
  originalMatchId?: any;
  originalMatchData?: any;
  riotId?: string | null;
}

interface GameResult {
  sessionId: string;
  gameId: string;
  winner: TeamColor | null;
  duration: number;
  endTime: Date;
  team1: any[];
  team2: any[];
  pickBanData: any;
  detectedByLCU: boolean;
  isCustomGame: boolean;
  originalMatchId?: any;
  originalMatchData?: any;
  riotId?: string | null;
}

// ✅ NOVO: Interface para status de votação dos jogadores
interface PlayerVoteStatus {
  summonerName: string;
  voteStatus: 'pending' | 'voted'; // ✅ CORREÇÃO: Apenas pending ou voted
  votedAt?: string; // ISO timestamp quando votou
  votedFor?: 'blue' | 'red'; // Qual time votou
  isCurrentUser?: boolean; // Se é o usuário logado via LCU
}

// ✅ DESABILITADO: Salvamento de logs em arquivo (por solicitação do usuário)
function logGameInProgress(...args: any[]) {
  // Apenas console.log para debug no DevTools
  console.log('[GameInProgress]', ...args);
}

@Component({
  selector: 'app-game-in-progress',
  standalone: true,
  imports: [CommonModule, WinnerConfirmationModalComponent, SpectatorsModalComponent],
  templateUrl: './game-in-progress.html',
  styleUrl: './game-in-progress.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class GameInProgressComponent implements OnInit, OnDestroy, OnChanges {
  // ✅ SIGNALS: Converter @Input → input<T>()
  gameData = input<GameData | null>(null);
  currentPlayer = input<any>(null);
  private readonly confirmation = inject(ConfirmService);

  // ✅ SIGNALS: Converter @Output → output<T>()
  onGameComplete = output<GameResult>();

  // ✅ SIGNALS: Game state convertido para signal()
  gameStatus = signal<'waiting' | 'in-progress' | 'ended'>('waiting');
  gameStartTime = signal<Date | null>(null);
  gameDuration = signal<number>(0);
  /** Os nomes dos campeões ainda não chegaram: a tela diz que está carregando (E324). */
  championsPending = signal(false);



  // ✅ SIGNALS: Modal de confirmação de vencedor manual
  showWinnerConfirmationModal = signal<boolean>(false);
  customMatchesForConfirmation = signal<any[]>([]);
  isAutoDetecting = signal<boolean>(false);

  // ✅ SIGNALS: Controle do modal de espectadores
  showSpectatorsModal = signal<boolean>(false);

  // ✅ SIGNALS: Status de votação dos jogadores
  playerVoteStatuses = signal<Map<string, PlayerVoteStatus>>(new Map());
  votedCount = signal<number>(0);
  totalPlayers = signal<number>(10);

  readonly decisionChoices: { choice: DecisionChoice; label: string }[] = [
    { choice: 'blue', label: 'Azul venceu' },
    { choice: 'red', label: 'Vermelho venceu' },
    { choice: 'cancel', label: 'Cancelar' },
  ];
  private readonly decisionVotes = signal<{ matchId: number; block: DecisionVotes } | null>(null);
  readonly voting = signal(false);
  /** Partida para a qual o servidor não deu placar: os botões voltam sem número (E477, E479). */
  private readonly boardless = signal<number | null>(null);
  /** Partida cujos relatos o servidor já disse: sem isso, zero não se afirma (E483). */
  private readonly heard = signal<number | null>(null);
  private boardQuery?: Subscription;
  private boardQueryMatch = 0;

  // ✅ NOVO: WebSocket subscription para atualizações em tempo real
  private voteWsSubscription?: Subscription;

  // ✅ NOVO: Array para gerenciar subscrições de observables (mesma técnica do draft confirmation)
  private subscriptions: Subscription[] = [];

  // ✅ SIGNALS: Getter para obter o matchId com fallback robusto
  get matchId(): number | undefined {
    // ✅ SIGNALS: Extrair valor do input signal
    const data = this.gameData();
    // Tentar todas as propriedades possíveis onde o backend pode enviar o ID
    return data?.matchId ||
      data?.id ||
      data?.originalMatchId;
  }

  // ✅ SIGNALS: Getter para obter summoner name do currentPlayer
  get summonerName(): string {
    // ✅ SIGNALS: Extrair valor do input signal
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

    // Prioridade 4: name
    if (player.name) {
      return player.name;
    }

    return '';
  }

  // Timers
  private gameTimer: Subscription | null = null;
  private reportTimer: Subscription | null = null;

  // Game tracking
  private currentGameSession: any = null;
  private readonly stopHistorySearch = new Subject<void>();
  /** Jogos do histórico já mandados ao servidor nesta partida. */
  private readonly reportedGames = new Set<number>();
  private reporting?: { matchId: number; name: string };

  // ✅ CACHE: Para evitar recalcular a cada ciclo de detecção de mudanças
  private cachedTeamPlayers: Map<TeamColor, any[]> = new Map();
  private cachedTeamBans: Map<TeamColor, any[]> = new Map();
  private cachedTeamPicks: Map<TeamColor, any[]> = new Map();
  private cachedIsBot: Map<string, boolean> = new Map(); // Cache para isBot
  private cachedProfileIconUrls: Map<string, Observable<string | null>> = new Map(); // Cache para URLs de ícones
  private cacheVersion: number = 0;

  constructor(
    private readonly apiService: ApiService,
    private readonly championService: ChampionService,
    private readonly profileIconService: ProfileIconService,
    public botService: BotService,
    private readonly cdr: ChangeDetectorRef,
    private electronEvents: ElectronEventsService
  ) { } ngOnInit() {
    logGameInProgress('🚀 [GameInProgress] Inicializando componente...');

    // ✅ SIGNALS: Extrair valor do input signal
    const data = this.gameData();

    logGameInProgress('📊 [GameInProgress] gameData recebido:', {
      hasGameData: !!data,
      originalMatchId: data?.originalMatchId,
      gameDataKeys: data ? Object.keys(data) : [],
      hasTeam1: !!(data?.team1),
      hasTeam2: !!(data?.team2),
      team1Length: data?.team1?.length || 0,
      team2Length: data?.team2?.length || 0,
      fullGameData: data
    });
    logGameInProgress('👤 [GameInProgress] currentPlayer:', this.currentPlayer());

    // ✅ NOVO: Identificar usuário atual
    this.identifyCurrentUser();

    // ✅ NOVO: Configurar listeners WebSocket para votação (migrando para observables)
    this.setupVoteWebSocketListeners();
    this.setupVoteObservables(); // ✅ NOVO: Usar observables do ElectronEventsService (mesma técnica do draft)

    this.readDecisionVotes();

    // ✅ SIGNALS: Verificar se temos gameData usando o valor extraído
    if (data) {
      this.initializeGame();

      // ✅ NOVO: Inicializar status de votação
      this.resetAllVoteStatuses();
      this.readReports();

      // ✅ NOVO: Notificar backend que este jogador JÁ ESTÁ vendo o game
      // Isso permite que o backend PARE de enviar retry desnecessário
      this.sendGameAcknowledgment();
    } else {
      logGameInProgress('⏳ [GameInProgress] Aguardando gameData...');
    }
  }

  ngOnChanges(changes: SimpleChanges) {
    logGameInProgress('🔄 [GameInProgress] ngOnChanges detectado:', changes);
    if (changes['gameData']) this.readDecisionVotes(); // o retrato da partida ativa traz o placar

    // ✅ CORREÇÃO: Detectar quando gameData é recebido
    if (changes['gameData']?.currentValue && !changes['gameData']?.previousValue) {
      logGameInProgress('🎮 [GameInProgress] gameData recebido via ngOnChanges, inicializando jogo...');
      this.invalidateCache(); // Limpar cache quando dados mudam
      this.initializeGame();

      // ✅ NOVO: Inicializar status de votação
      this.resetAllVoteStatuses();
    } else if (changes['gameData']?.currentValue) {
      this.acertarRelogio(changes['gameData'].previousValue);
    }
    if (changes['gameData']?.currentValue) this.readReports();
  }

  /** Para a mesma partida vale o maior tempo que o servidor já contou: o aviso guardado é velho (E338). */
  private acertarRelogio(anterior: any): void {
    const partida: any = this.gameData();
    const decorrido = partida.elapsedSeconds ?? partida.pickBanData?.elapsedSeconds ?? 0;
    const inicio = new Date(Date.now() - decorrido * 1000);
    const atual = this.gameStartTime();
    if (atual && atual <= inicio && String(anterior?.matchId) === String(partida.matchId)) return;
    this.gameStartTime.set(inicio);
    this.gameDuration.set(decorrido);
  }

  /**
   * ✅ NOVO: Invalidar cache quando dados mudam
   */
  private invalidateCache(): void {
    this.cacheVersion++;
    this.cachedTeamPlayers.clear();
    this.cachedTeamBans.clear();
    this.cachedTeamPicks.clear();
    this.cachedIsBot.clear();
    this.cachedProfileIconUrls.clear();
  }

  /**
   * ✅ NOVO: Wrapper com cache para botService.isBot()
   * Evita chamadas recursivas no template
   */
  isPlayerBot(player: any): boolean {
    if (!player) return false;

    // Criar chave única para o jogador
    const key = player.id || player.summonerName || player.name || JSON.stringify(player);

    // Verificar cache
    if (this.cachedIsBot.has(key)) {
      return this.cachedIsBot.get(key)!;
    }

    // Calcular e armazenar no cache
    const isBot = this.botService.isBot(player);
    this.cachedIsBot.set(key, isBot);
    return isBot;
  }

  ngOnDestroy() {
    // o jogo do LoL pode acabar depois: o relato não depende desta tela
    if (this.reportTimer && this.reporting) {
      reportAfterLeaving(this.apiService, this.reporting.matchId, this.reporting.name, this.reportedGames);
    }
    this.stopHistorySearch.next();
    this.stopTimers();
    this.cleanupVoteWebSocketListeners(); // ✅ NOVO: Limpar listeners WebSocket

    // ✅ CRÍTICO: Limpar todas as subscrições de observables
    this.subscriptions.forEach(sub => sub.unsubscribe());
    this.subscriptions = [];
    logGameInProgress('[GameInProgress] ✅ Subscrições de observables limpas');
  } private initializeGame() {
    logGameInProgress('🎮 [GameInProgress] Inicializando jogo...');
    this.logGameDataSnapshot();

    if (!this.ensureGameData()) {
      return;
    }

    this.setupInitialState();
    this.normalizePickBanDataSafe();

    // ✅ CORREÇÃO: Garantir que campeões sejam carregados antes de hidratar
    this.loadChampionsAndHydrate();

    // Start game timer only
    this.startGameTimer();
    this.startResultReport();
  }

  /** Cada app lê o fim do jogo no próprio LoL e manda o relato, sem ninguém clicar (E353). */
  private startResultReport(): void {
    if (!this.apiService.isElectron()) return;

    this.reportTimer?.unsubscribe();
    this.reportTimer = timer(0, REPORT_EVERY_MS).pipe(
      exhaustMap(() => {
        const player = this.currentPlayer();
        const name = player?.gameName && player?.tagLine
          ? `${player.gameName}#${player.tagLine}`
          : this.summonerName;
        const matchId = this.matchId;
        if (!matchId || !name) return EMPTY;
        this.reporting = { matchId, name };
        // LoL fechado ou servidor fora: tenta de novo na próxima volta
        return from(reportFinishedGame(this.apiService, matchId, name, this.reportedGames))
          .pipe(catchError(() => EMPTY));
      })
    ).subscribe(answer => {
      // votos de sobra e a partida segue aberta: quem jogou precisa saber por quê
      if (answer?.hasConsensus && !answer.linked && answer.linkReason) {
        void this.confirmation.tell(answer.linkReason, this.matchId);
      }
    });
  }

  /**
   * ✅ NOVO: Carrega campeões do Data Dragon e depois hidrata os jogadores
   */
  private loadChampionsAndHydrate(): void {
    this.championsPending.set(true);
    // Tentar carregar qualquer campeão para forçar o carregamento do cache
    this.championService.getChampionById(1).subscribe({
      next: () => {
        logGameInProgress('✅ Cache de campeões carregado, hidratando jogadores...');
        // Aguardar um pouco para garantir que o cache foi populado
        setTimeout(() => {
          this.hydratePlayersFromPickBanData();
          this.championsPending.set(false);
        }, 100);
      },
      error: (err: any) => {
        logGameInProgress('⚠️ Erro ao carregar cache de campeões:', err);
        // Tentar hidratar mesmo assim
        this.hydratePlayersFromPickBanData();
        this.championsPending.set(false);
      }
    });
  }

  /**
   * ✅ NOVO: Resolve nomes de campeões no pickBanData quando vêm como "Champion X"
   */
  private resolveChampionNamesInPickBanData(pickBanData: any): void {
    if (!pickBanData) return;

    const resolveChampionInAction = (action: any) => {
      if (!action) return;

      // Se já tem nome válido, não precisa resolver
      if (action.championName && !action.championName.startsWith('Champion ')) return;

      // Extrair championId
      const championId = action.championId || action.champion_id || action.champion?.id;
      if (!championId) return;

      const idNum = typeof championId === 'string' ? parseInt(championId, 10) : championId;
      const realName = this.getChampionNameById(idNum);

      if (realName && realName !== 'Minion') {
        action.championName = realName;
        if (action.champion) {
          action.champion.name = realName;
        } else {
          action.champion = { id: idNum, name: realName };
        }
      }
    };

    // Resolver em team1 e team2 (estrutura do banco)
    if (pickBanData.team1 && Array.isArray(pickBanData.team1)) {
      pickBanData.team1.forEach((player: any) => {
        if (player.actions && Array.isArray(player.actions)) {
          player.actions.forEach(resolveChampionInAction);
        }
      });
    }

    if (pickBanData.team2 && Array.isArray(pickBanData.team2)) {
      pickBanData.team2.forEach((player: any) => {
        if (player.actions && Array.isArray(player.actions)) {
          player.actions.forEach(resolveChampionInAction);
        }
      });
    }

    // Resolver em teams.blue e teams.red (estrutura alternativa)
    if (pickBanData.teams) {
      if (pickBanData.teams.blue?.players) {
        pickBanData.teams.blue.players.forEach((player: any) => {
          if (player.actions && Array.isArray(player.actions)) {
            player.actions.forEach(resolveChampionInAction);
          }
        });
      }
      if (pickBanData.teams.red?.players) {
        pickBanData.teams.red.players.forEach((player: any) => {
          if (player.actions && Array.isArray(player.actions)) {
            player.actions.forEach(resolveChampionInAction);
          }
        });
      }
    }

    // Resolver em actions diretas
    if (pickBanData.actions && Array.isArray(pickBanData.actions)) {
      pickBanData.actions.forEach(resolveChampionInAction);
    }

    logGameInProgress('✅ [GameInProgress] Nomes de campeões resolvidos no pickBanData');
  }

  // ✅ NOVO: Hidratar campeões dos jogadores usando pick_ban_data (suporta resume/polling)
  private hydratePlayersFromPickBanData(): void {
    try {
      if (!this.gameData) return;

      // ✅ RESOLUÇÃO DIRETA: Resolver campeões diretamente nos jogadores de team1/team2
      const resolvePlayerChampion = (player: any) => {
        if (!player) return;

        // Extrair championId das actions do jogador
        let championId: number | null = null;

        if (player.actions && Array.isArray(player.actions)) {
          const pickAction = player.actions.find((a: any) =>
            a.type === 'pick' || a.phase?.includes('pick')
          );

          if (pickAction) {
            const id = pickAction.championId || pickAction.champion_id || pickAction.champion?.id;
            championId = typeof id === 'string' ? parseInt(id, 10) : id;
            logGameInProgress(`🔍 Extraído championId das actions: ${championId} para ${player.summonerName}`);
          }
        }

        // Se não encontrou nas actions, tentar no próprio player
        if (!championId) {
          const id = player.championId || player.champion_id || player.champion?.id;
          championId = typeof id === 'string' ? parseInt(id, 10) : id;
          if (championId) {
            logGameInProgress(`🔍 Extraído championId do player: ${championId} para ${player.summonerName}`);
          }
        }

        // Resolver nome do campeão
        if (championId) {
          const championName = this.getChampionNameById(championId);
          logGameInProgress(`🔍 Tentando resolver championId ${championId}: resultado = ${championName}`);

          if (championName && championName !== 'Minion') {
            player.championId = championId;
            player.championName = championName;
            player.champion = {
              id: championId,
              name: championName
            };

            logGameInProgress(`✅ Resolvido campeão para ${player.summonerName}: ${championName} (ID: ${championId})`);
          }
        }
      };

      // Hidratar times
      const data = this.gameData();
      if (data && Array.isArray(data.team1)) {
        logGameInProgress('🔍 Resolvendo campeões do Team 1...');
        data.team1.forEach(resolvePlayerChampion);
      }
      if (data && Array.isArray(data.team2)) {
        logGameInProgress('🔍 Resolvendo campeões do Team 2...');
        data.team2.forEach(resolvePlayerChampion);
      }

      logGameInProgress('✅ [GameInProgress] Jogadores hidratados com nomes de campeões');
    } catch (e) {
      logGameInProgress('⚠️ [GameInProgress] Falha ao hidratar jogadores via pick_ban_data:', e);
    }
  }

  private logGameDataSnapshot(): void {
    const data = this.gameData();
    logGameInProgress('📊 [GameInProgress] gameData atual:', {
      gameData: data,
      hasGameData: !!data,
      sessionId: data?.sessionId,
      team1Length: data?.team1?.length || 0,
      team2Length: data?.team2?.length || 0,
      team1Sample: data?.team1?.[0],
      team2Sample: data?.team2?.[0]
    });
  }

  private ensureGameData(): boolean {
    // ✅ SIGNALS: Extrair valor do input signal
    const data = this.gameData();

    if (!data) {
      logGameInProgress('❌ [GameInProgress] gameData não está disponível');
      return false;
    }

    // ✅ CORREÇÃO: Verificar se temos os dados mínimos necessários
    if (!data.team1 || !data.team2) {
      logGameInProgress('❌ [GameInProgress] Dados dos times não estão disponíveis:', {
        hasTeam1: !!data.team1,
        hasTeam2: !!data.team2,
        gameDataKeys: Object.keys(data)
      });
      return false;
    }

    if (data.team1.length === 0 || data.team2.length === 0) {
      logGameInProgress('❌ [GameInProgress] Times estão vazios:', {
        team1Length: data.team1.length,
        team2Length: data.team2.length
      });
      return false;
    }

    return true;
  }

  private setupInitialState(): void {
    // o relógio continua do que o servidor contou; reabrir o app não zera a duração (E326)
    const partida: any = this.gameData();
    const decorrido = partida?.elapsedSeconds ?? partida?.pickBanData?.elapsedSeconds ?? 0;
    this.gameStartTime.set(new Date(Date.now() - decorrido * 1000));
    this.gameDuration.set(decorrido);
    this.gameStatus.set('waiting');

    // ✅ SIGNALS: Extrair valor do input signal para log
    const data = this.gameData();
    logGameInProgress('✅ [GameInProgress] Partida inicializada com sucesso:', {
      sessionId: data?.sessionId,
      team1: data?.team1?.length || 0,
      team2: data?.team2?.length || 0,
      isCustom: data?.isCustomGame
    });
  }

  private normalizePickBanDataSafe(): void {
    try {
      // ✅ SIGNALS: Extrair valor do input signal
      const data = this.gameData();
      if (!data) return;

      const maybePickBan = (this as any)._normalizedPickBanData || null;
      if (maybePickBan) return;

      let parsedPickBan: any = null;
      const pb = (this.gameData as any).pickBanData;
      const dr = (this.gameData as any).draftResults;

      if (pb) {
        parsedPickBan = typeof pb === 'string' ? JSON.parse(pb) : pb;
      } else if (dr) {
        parsedPickBan = typeof dr === 'string' ? JSON.parse(dr) : dr;
      }

      // ✅ Normalização das phases: garantir team 'blue'/'red', champion {id,name}, e locked boolean
      if (parsedPickBan && Array.isArray(parsedPickBan.phases)) {
        const normalizeTeam = (team: any, teamId?: any): 'blue' | 'red' | undefined => {
          // Suporta 1/2, '1'/'2', 100/200, 'blue'/'red'
          if (team === 'blue' || team === 'red') return team;
          const t = typeof team === 'string' ? parseInt(team, 10) : team;
          const tid = typeof teamId === 'string' ? parseInt(teamId, 10) : teamId;
          let value: number | undefined = undefined;
          if (Number.isFinite(t)) {
            value = t as number;
          } else if (Number.isFinite(tid)) {
            value = tid as number;
          }
          if (value === 1 || value === 100) return 'blue';
          if (value === 2 || value === 200) return 'red';
          return undefined;
        };

        const normalizedPhases = parsedPickBan.phases.map((phase: any) => {
          const teamNormalized = normalizeTeam(phase.team, phase.teamId);
          let action = phase.action || phase.type;
          if (!action) {
            if (phase.phase === 'bans') action = 'ban';
            else if (phase.phase === 'picks') action = 'pick';
          }

          // Normalizar champion
          let championObj = phase.champion;
          const championId = phase.championId || phase.champion_id || phase.champion?.id;
          if (!championObj && (championId || championId === 0)) {
            const idNum = typeof championId === 'string' ? parseInt(championId, 10) : championId;
            const name = this.getChampionNameById(idNum || 0) || undefined;
            championObj = { id: idNum, name };
          } else if (championObj && typeof championObj === 'object') {
            if (championObj.id != null && championObj.name == null) {
              const name = this.getChampionNameById(typeof championObj.id === 'string' ? parseInt(championObj.id, 10) : championObj.id);
              if (name && name !== 'Minion') championObj = { ...championObj, name };
            }
          }

          // locked padrão: true se tem champion; respeita flags alternativas
          const locked = phase.locked === true || phase.completed === true || phase.done === true || !!championObj;

          return {
            ...phase,
            team: teamNormalized || phase.team,
            action,
            champion: championObj,
            locked
          };
        });

        (this as any)._normalizedPickBanData = { ...parsedPickBan, phases: normalizedPhases };
      } else {
        // Sem phases ou estrutura desconhecida: ainda assim armazenar o bruto para fallbacks
        (this as any)._normalizedPickBanData = parsedPickBan || null;
      }

      const currentData = this.gameData();
      if ((this as any)._normalizedPickBanData && !currentData?.pickBanData && dr) {
        logGameInProgress('✅ [GameInProgress] pickBanData normalizado a partir de draftResults');
      }
    } catch (e) {
      logGameInProgress('⚠️ [GameInProgress] Falha ao normalizar pickBanData:', e);
    }
  }

  private startGameTimer() {
    this.gameTimer = interval(1000).subscribe(() => {
      const startTime = this.gameStartTime();
      if (startTime) {
        this.gameDuration.set(Math.floor((Date.now() - startTime.getTime()) / 1000));
      }
    });
  }

  // ❌ REMOVIDO: Sistema de detecção automática durante o jogo
  // TODO sistema de "live match linking" foi removido - agora usa apenas votação manual

   // Novo método para completar jogo com dados reais do LCU
  private autoCompleteGameWithRealData(winner: TeamColor | null, detectedByLCU: boolean, lcuMatchData: any) {
    const data = this.gameData();
    if (!data) return;

    const result: GameResult = {
      sessionId: data.sessionId,
      gameId: this.generateGameId(),
      winner: winner,
      duration: this.gameDuration(),
      endTime: new Date(),
      team1: data.team1,
      team2: data.team2,
      pickBanData: data.pickBanData,
      detectedByLCU: detectedByLCU,
      isCustomGame: true,
      originalMatchId: data.originalMatchId || lcuMatchData.gameId,
      originalMatchData: lcuMatchData, // Incluir dados completos da partida do LCU
      riotId: data.riotId || (lcuMatchData.platformId ? `${lcuMatchData.platformId}_${lcuMatchData.gameId}` : `BR1_${lcuMatchData.gameId}`)
    };

    logGameInProgress('✅ Partida concluída automaticamente com dados reais do LCU:', result);
    this.onGameComplete.emit(result);
  }

  // =============== Votos dos 10 para encerrar (P24h) ===============

  private get votes(): DecisionVotes | null {
    const current = this.decisionVotes();
    return current && current.matchId === Number(this.matchId) ? current.block : null;
  }

  private get voterName(): string {
    return fullName(this.currentPlayer()) || this.summonerName;
  }

  get hasBoard(): boolean {
    return !!this.votes;
  }

  /** Sem placar e sem resposta: não se mostra número nem se vota às cegas (E477). */
  get awaitingVotes(): boolean {
    return !this.votes && this.boardless() !== Number(this.matchId);
  }

  get reportsUnknown(): boolean {
    return !this.votes && this.heard() !== Number(this.matchId) && this.getVoteCount().voted === 0;
  }

  get unknownReportsText(): string {
    return this.awaitingVotes ? 'Carregando votos...' : 'Votos ainda não recebidos';
  }

  get votesRequired(): number {
    return this.votes?.required ?? 6;
  }

  choiceVoters(choice: DecisionChoice): string[] {
    return this.votes?.[choice]?.voters ?? [];
  }

  choiceVotes(choice: DecisionChoice): number {
    return this.votes?.[choice]?.votes ?? 0;
  }

  missingVotes(choice: DecisionChoice): number {
    return Math.max(0, this.votesRequired - this.choiceVotes(choice));
  }

  myChoice(): DecisionChoice | null {
    const me = this.voterName;
    return this.decisionChoices.find(({ choice }) => this.choiceVoters(choice).some((name) => sameName(name, me)))
      ?.choice ?? null;
  }

  private readDecisionVotes(): void {
    const data: any = this.gameData();
    this.applyDecisionVotes(data?.matchId ?? this.matchId, data?.decisionVotes ?? data?.pickBanData?.decisionVotes);
    this.askBoard();
  }

  /** O aviso de início, inclusive o que o app reenvia, não traz o placar: pede na hora (E477). */
  private askBoard(): void {
    const name = this.voterName;
    const matchId = Number(this.matchId);
    if (!name || !matchId || !this.awaitingVotes) return;
    if (this.boardQuery && !this.boardQuery.closed && this.boardQueryMatch === matchId) return;
    this.boardQuery?.unsubscribe(); // a pergunta da partida anterior não vale para esta
    this.boardQueryMatch = matchId;
    // toda resposta solta os botões e o servidor decide o voto: nada prende a tela (E479)
    const answered = (match?: any) => {
      if (Number(this.matchId) !== matchId) return;
      const mine = Number(match?.matchId ?? match?.id) === matchId && match.status === 'in_progress';
      if (!mine || !match.decisionVotes) this.boardless.set(matchId);
      if (!mine) return;
      this.heard.set(matchId); // o servidor antigo responde sem `votedPlayers`: valem os avisos
      this.applyDecisionVotes(matchId, match.decisionVotes);
      this.readReports(match.votedPlayers);
    };
    this.boardQuery = this.apiService.getMyActiveMatch(name)
      .pipe(retry({ count: 2, delay: 3000 })) // o servidor pode estar subindo
      .subscribe({ next: answered, error: () => answered() });
    this.subscriptions.push(this.boardQuery);
  }

  /** Jogo parado, como veio com a partida (E465): o retrato periódico vale, mesmo sem os campos. */
  stuckGame(): { linkGameId?: number; linkReason?: string } {
    const data: any = this.gameData();
    return data && 'linkGameId' in data ? data : data?.pickBanData ?? {};
  }

  /** O que o servidor já recebeu do LoL, no retrato da partida: atrasado, não apaga nada (E455). */
  private readReports(received?: string[]): void {
    const data: any = this.gameData();
    const reported: string[] | undefined = received ?? data?.votedPlayers ?? data?.pickBanData?.votedPlayers;
    if (!Array.isArray(reported)) return;
    const shown = [...(data.team1 || []), ...(data.team2 || [])]
      .filter((player) => player.voteStatus === 'voted')
      .map((player) => player.summonerName);
    this.handleVoteProgress({ matchId: this.matchId, votedPlayers: [...shown, ...reported] });
  }

  /** Placar de outra partida, repetido ou mais velho que o da tela não vale. */
  private applyDecisionVotes(matchId: unknown, block: DecisionVotes | undefined): void {
    if (!block || Number(matchId) !== Number(this.matchId)) return;
    const current = this.decisionVotes();
    if (current?.matchId === Number(matchId) && block.revision <= current.block.revision) return;
    this.decisionVotes.set({ matchId: Number(matchId), block });
  }

  cancelGame(): Promise<void> {
    return this.decide('cancel');
  }

  /**
   * Vota, troca ou retira o voto. Quando o voto fecha a partida, quem tira os 10 da tela é o aviso
   * do servidor: a tela não sai por conta própria.
   */
  async decide(choice: DecisionChoice): Promise<void> {
    const matchId = this.matchId;
    if (!matchId) {
      void this.confirmation.tell('Erro: ID da partida não encontrado');
      return;
    }
    const name = this.voterName;
    const withdraw = this.myChoice() === choice;
    this.voting.set(true);
    try {
      if (!withdraw && !(await this.confirmVote(choice, name, matchId))) return;
      const response: any = await firstValueFrom(
        this.apiService.decisionVote(matchId, name, withdraw ? null : choice),
      );
      this.applyDecisionVotes(matchId, response?.decisionVotes);
    } catch (error: any) {
      logGameInProgress('❌ [GameInProgress] Voto não registrado:', error);
      void this.confirmation.tell(
        'Não foi possível registrar o voto: ' + (error?.error?.detail || error?.message || 'erro desconhecido'),
        matchId,
      );
    } finally {
      this.voting.set(false);
    }
  }

  /** Só promete que dá para retirar quando o voto não encerra na hora (E485, E495). */
  private cancelQuestion(): string {
    const question = 'Votar para cancelar esta partida?';
    if (!this.hasBoard) return `${question} Ela é cancelada com os votos necessários.`;
    if (this.missingVotes('cancel') === 1) return `${question} O seu voto basta: ela é cancelada na hora.`;
    return `${question} Ela só é cancelada com ${this.votesRequired} votos; até lá você pode retirar o seu.`;
  }

  /** O administrador decide sozinho e não desfaz; de um jogador, só o cancelar pergunta. */
  private async confirmVote(choice: DecisionChoice, name: string, matchId: number): Promise<boolean> {
    let admin = false;
    try {
      admin = !!name && (await firstValueFrom(this.apiService.checkSpecialUserStatus(name))) === true;
    } catch {
      void this.confirmation.tell(ADMIN_UNKNOWN, matchId);
      return false;
    }
    const cancel = choice === 'cancel';
    if (admin) {
      const effect = cancel ? 'a partida é cancelada' : `o ${this.getTeamName(choice)} vence a partida`;
      return this.confirmation.ask(
        `Você é administrador: seu voto decide sozinho e ${effect} agora, para todos.`,
        cancel ? 'Cancelar partida' : 'Declarar vencedor', 'Voltar', matchId);
    }
    if (!cancel) return true;
    return this.confirmation.ask(
      this.cancelQuestion(),
      'Votar para cancelar', 'Voltar', matchId);
  }

  // ✅ NOVO: Callbacks do modal de confirmação de vencedor
  onWinnerConfirmed(data: { match: any, winner: 'blue' | 'red' }) {
    logGameInProgress('✅ Vencedor confirmado pelo usuário:', data.winner);
    logGameInProgress('📊 Partida selecionada:', data.match);

    // Fechar modal
    this.showWinnerConfirmationModal.set(false);

    // Completar jogo com dados da partida do LCU
    this.autoCompleteGameWithRealData(data.winner, true, data.match);
  }

  onWinnerConfirmationCancelled() {
    logGameInProgress('🚫 Confirmação de vencedor cancelada pelo usuário');
    this.showWinnerConfirmationModal.set(false);
    this.customMatchesForConfirmation.set([]);
    this.isAutoDetecting.set(false);
    this.cdr.markForCheck();
  }

  // ✅ NOVO: Retorna todos os jogadores (team1 + team2)
  getAllPlayers(): any[] {
    const data = this.gameData();
    if (!data) return [];
    const team1 = data.team1 || [];
    const team2 = data.team2 || [];
    return [...team1, ...team2];
  }

  // ❌ REMOVIDO: Detecção automática de vencedor desabilitada

  // ✅ NOVO: Método para identificar vencedor manualmente via modal
  async retryAutoDetection() {
    const matchId = this.matchId;
    const stillHere = () => this.matchId === matchId;
    this.isAutoDetecting.set(true);
    this.cdr.markForCheck();

    try {
      // E415: "ainda não" é tratado lá; fechar a tela ou trocar de partida encerra
      const matches = await firstValueFrom(
        recentCustomGames(this.apiService, 3, stillHere).pipe(takeUntil(this.stopHistorySearch)),
        { defaultValue: null }
      );
      if (!matches || !stillHere()) return;

      if (!matches.length) {
        void this.confirmation.tell(NO_CUSTOM_GAME, matchId);
        return;
      }
      // aceitar 8, 9 ou 10 jogadores
      const valid = matches.filter((m: any) => m.participants?.length >= 8);
      if (!valid.length) {
        void this.confirmation.tell('As partidas encontradas não possuem dados completos. Tente novamente em alguns segundos.', matchId);
        return;
      }

      this.customMatchesForConfirmation.set(valid);
      this.showSpectatorsModal.set(false); // a escolha do vencedor vem para a frente (E317)
      this.confirmation.dismissAll();
      this.showWinnerConfirmationModal.set(true);
    } catch (error: any) {
      logGameInProgress('❌ Erro ao buscar histórico do LCU:', error);
      if (!stillHere()) return;
      void this.confirmation.tell(historyProblem(error), matchId);
    } finally {
      this.isAutoDetecting.set(false);
      this.cdr.markForCheck();
    }
  }

  // ❌ REMOVIDO: Sistema de busca e comparação de partidas LCU
  // Agora usa apenas seleção manual das últimas 3 custom matches

  // ❌ REMOVIDO: Modals de confirmação de partida detectada automaticamente

  // Get champion name by ID (helper method)
  getChampionNameById(championId: number): string | null {
    if (!championId) return null;
    // sem a lista da Riot, vale o nome que o servidor mandou na ação do draft (E425)
    const doServidor = () => championFromActions(this.gameData()?.pickBanData, championId)?.name ?? null;

    try {
      // ✅ CORREÇÃO: Usar o ChampionService que tem cache de todos os campeões
      const championName = this.championService.getChampionName(championId);

      // Se retornou "Champion X", significa que não está no cache
      if (championName && !championName.startsWith('Champion ')) {
        return championName;
      }

      // Se retornou no formato "Champion X", retornar null para indicar que não encontrou
      logGameInProgress(`⚠️ Campeão ${championId} não encontrado no cache do ChampionService`);
      return doServidor();
    } catch (error) {
      logGameInProgress('⚠️ [GameInProgress] Erro ao usar ChampionService:', error);
      return doServidor();
    }
  }


  formatGameDuration(gameDuration: number): string {
    if (!gameDuration) return 'Duração não disponível';
    const minutes = Math.floor(gameDuration / 60);
    const seconds = gameDuration % 60;
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
  }

  // Missing utility methods
  private stopTimers(): void {
    if (this.gameTimer) {
      this.gameTimer.unsubscribe();
      this.gameTimer = null;
    }
    if (this.reportTimer) {
      this.reportTimer.unsubscribe();
      this.reportTimer = null;
    }

    // ❌ REMOVIDO: linking state
  }

  private generateGameId(): string {
    return 'game_' + Date.now() + '_' + Math.random().toString(36).substring(2, 11);
  }

  // ❌ REMOVIDO: Métodos de detecção automática não são mais usados

  // ❌ REMOVIDO: Método de comparação com histórico não é mais usado

  
  // Template helper methods
  getGameStatusIcon(): string {
    const status = this.gameStatus();
    switch (status) {
      case 'waiting': return '⏳';
      case 'in-progress': return '🎮';
      case 'ended': return '🏁';
      default: return '❓';
    }
  }

  getGameStatusText(): string {
    const status = this.gameStatus();
    switch (status) {
      case 'waiting': return 'Aguardando início';
      case 'in-progress': return 'Jogo em andamento';
      case 'ended': return 'Jogo finalizado';
      default: return 'Status desconhecido';
    }
  }

  getGameDurationFormatted(): string {
    const duration = this.gameDuration();
    const minutes = Math.floor(duration / 60);
    const seconds = duration % 60;
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
  }

  getTeamColor(team: TeamColor): string {
    return team === 'blue' ? '#4FC3F7' : '#F44336';
  }

  getTeamName(team: TeamColor): string {
    return team === 'blue' ? 'Time Azul' : 'Time Vermelho';
  }

  getTeamPlayers(team: TeamColor): any[] {
    // ✅ CACHE: Retornar do cache se disponível
    if (this.cachedTeamPlayers.has(team)) {
      return this.cachedTeamPlayers.get(team)!;
    }

    const data = this.gameData();
    if (!data) {
      return [];
    }

    const players = team === 'blue' ? data.team1 : data.team2;
    const result = players || [];

    // ✅ CACHE: Armazenar resultado
    this.cachedTeamPlayers.set(team, result);

    return result;
  }

  getMyTeam(): TeamColor | null {
    const data = this.gameData();
    const player = this.currentPlayer();
    if (!data || !player) return null;

    const isInTeam1 = data.team1.some((p: any) =>
      p.id === player?.id ||
      p.summonerName === player?.summonerName
    );

    if (isInTeam1) return 'blue';

    const isInTeam2 = data.team2.some((p: any) =>
      p.id === player?.id ||
      p.summonerName === player?.summonerName
    );

    if (isInTeam2) return 'red';

    return null;
  }

  /**
   * Retorna o Observable da URL do ícone de perfil se for humano, ou null se for bot
   * ✅ COM CACHE para evitar chamadas recursivas ao LCU
   */
  getProfileIconUrlIfHuman(player: any): Observable<string | null> {
    // ✅ CORREÇÃO: Usar método com cache
    if (this.isPlayerBot(player)) {
      return of(null);
    }
    const identifier = player.summonerName || player.name || player.displayName || player.gameName;
    if (!identifier) return of(null);

    // ✅ CACHE: Verificar se já temos o Observable em cache
    if (this.cachedProfileIconUrls.has(identifier)) {
      return this.cachedProfileIconUrls.get(identifier)!;
    }

    // ✅ CACHE: Criar Observable e armazenar em cache
    const iconUrl$: Observable<string | null> = this.profileIconService.getProfileIconUrl(identifier).pipe(
      shareReplay(1) // Compartilhar o resultado entre múltiplos subscribers
    ) as Observable<string | null>;
    this.cachedProfileIconUrls.set(identifier, iconUrl$);
    return iconUrl$;
  }

  // Métodos de notificação simplificados (podem ser integrados com um serviço de notificações mais complexo)
  private showSuccessNotification(title: string, message: string): void {
    void this.confirmation.tell(`✅ ${title}\n${message}`);
  }

  private showErrorNotification(title: string, message: string): void {
    void this.confirmation.tell(`❌ ${title}\n${message}`);
  }

  // ✅ NOVO: Métodos para obter bans dos times
  getTeamBans(team: TeamColor): any[] {
    logGameInProgress(`🔍 [GameInProgress] getTeamBans chamado para team: ${team}`);

    // ✅ TEMPORÁRIO: Limpar cache para debug
    this.cachedTeamBans.clear();

    // ✅ CACHE: Retornar do cache se disponível
    if (this.cachedTeamBans.has(team)) {
      logGameInProgress(`✅ [GameInProgress] Retornando bans do cache para team: ${team}`);
      return this.cachedTeamBans.get(team)!;
    }

    // Extrair valor do signal gameData
    const gameDataValue = this.gameData();

    // ✅ PRIORIDADE 1: Fallback direto no gameData (estrutura que o backend está enviando)
    if (team === 'blue' && Array.isArray((gameDataValue as any)?.blueBans)) {
      const bans = (gameDataValue as any).blueBans.map((championId: any) => ({
        champion: { id: championId, name: this.getChampionNameById(championId) },
        championName: this.getChampionNameById(championId),
        championId: championId
      }));
      if (bans.length > 0) {
        logGameInProgress(`✅ [GameInProgress] Bans diretos do gameData encontrados para time ${team}:`, bans);
        this.cachedTeamBans.set(team, bans);
        return bans;
      }
    } else if (team === 'red' && Array.isArray((gameDataValue as any)?.redBans)) {
      const bans = (gameDataValue as any).redBans.map((championId: any) => ({
        champion: { id: championId, name: this.getChampionNameById(championId) },
        championName: this.getChampionNameById(championId),
        championId: championId
      }));
      if (bans.length > 0) {
        logGameInProgress(`✅ [GameInProgress] Bans diretos do gameData encontrados para time ${team}:`, bans);
        this.cachedTeamBans.set(team, bans);
        return bans;
      }
    }

    // Usar pickBanData normalizado se existir
    const normalizedPickBan = (this as any)._normalizedPickBanData;
    const data = this.gameData();
    const hasPickBan = !!(normalizedPickBan || data?.pickBanData);
    if (!hasPickBan) {
      this.cachedTeamBans.set(team, []);
      return [];
    }

    try {
      const pickBanData = normalizedPickBan || data?.pickBanData;

      logGameInProgress(`🔍 [GameInProgress] pickBanData para team ${team}:`, pickBanData);
      logGameInProgress(`🔍 [GameInProgress] blueBans:`, pickBanData?.blueBans);
      logGameInProgress(`🔍 [GameInProgress] redBans:`, pickBanData?.redBans);

      // ✅ NOVO: Debug da estrutura completa do gameData
      logGameInProgress(`🔍 [GameInProgress] gameData completo:`, gameDataValue);
      logGameInProgress(`🔍 [GameInProgress] gameData.blueBans:`, (gameDataValue as any)?.blueBans);
      logGameInProgress(`🔍 [GameInProgress] gameData.redBans:`, (gameDataValue as any)?.redBans);

      // ✅ CORREÇÃO: Extrair bans das phases (estrutura correta)
      if (Array.isArray(pickBanData?.phases)) {
        const teamBans = pickBanData.phases
          .filter((phase: any) =>
            phase.action === 'ban' &&
            phase.team === team &&
            phase.champion &&
            phase.locked
          )
          .map((phase: any) => ({
            champion: phase.champion,
            championName: phase.champion?.name,
            championId: phase.champion?.id
          }));

        if (teamBans.length > 0) {
          this.cachedTeamBans.set(team, teamBans);
          return teamBans;
        }
        // Se não encontramos nas phases (campos não preenchidos), continuar para fallbacks abaixo
      }

      // ✅ FALLBACK: Verificar estrutura alternativa para dados de partida real
      if (team === 'blue' && pickBanData?.team1Bans) {
        const bans = (pickBanData.team1Bans || []).map((b: any) => ({
          champion: b.champion || (b.championId != null ? { id: b.championId, name: this.getChampionNameById(b.championId) } : undefined),
          championName: b.champion?.name || b.championName || (b.championId != null ? this.getChampionNameById(b.championId) : undefined),
          championId: b.champion?.id ?? b.championId
        }));
        if (bans.length > 0) {
          this.cachedTeamBans.set(team, bans);
          return bans;
        }
      } else if (team === 'red' && pickBanData?.team2Bans) {
        const bans = (pickBanData.team2Bans || []).map((b: any) => ({
          champion: b.champion || (b.championId != null ? { id: b.championId, name: this.getChampionNameById(b.championId) } : undefined),
          championName: b.champion?.name || b.championName || (b.championId != null ? this.getChampionNameById(b.championId) : undefined),
          championId: b.champion?.id ?? b.championId
        }));
        if (bans.length > 0) {
          this.cachedTeamBans.set(team, bans);
          return bans;
        }
      }

      // ✅ NOVO: Fallback via actions (se existir)
      if (Array.isArray(pickBanData?.actions)) {
        const normalizeTeam = (t: any): TeamColor | null => {
          if (t === 'blue' || t === 'red') return t;
          const n = typeof t === 'string' ? parseInt(t, 10) : t;
          if (n === 1 || n === 100) return 'blue';
          if (n === 2 || n === 200) return 'red';
          return null;
        };
        const bans = pickBanData.actions
          .filter((a: any) => (a.action === 'ban' || a.type === 'ban') && normalizeTeam(a.team) === team && (a.locked || a.completed || a.done || a.championId != null || a.champion))
          .map((a: any) => {
            const id = a.champion?.id ?? a.championId;
            const name = a.champion?.name ?? (id != null ? this.getChampionNameById(id) : undefined);
            return {
              champion: a.champion || (id != null ? { id, name } : undefined),
              championName: name,
              championId: id
            };
          });
        if (bans.length > 0) {
          this.cachedTeamBans.set(team, bans);
          return bans;
        }
      }

      // ✅ NOVO: Verificar estrutura de dados da partida real (Riot API)
      if (Array.isArray(pickBanData?.bans)) {
        const teamId = team === 'blue' ? 100 : 200;
        const teamBans = pickBanData.bans
          .filter((ban: any) => ban.teamId === teamId)
          .map((ban: any) => ({
            champion: { id: ban.championId, name: this.getChampionNameById(ban.championId) },
            championName: this.getChampionNameById(ban.championId),
            championId: ban.championId
          }));

        logGameInProgress(`✅ [GameInProgress] Bans da partida real encontrados para time ${team}:`, teamBans);
        // ✅ CACHE: Armazenar resultado
        this.cachedTeamBans.set(team, teamBans);
        return teamBans;
      }

      // ✅ NOVO: Fallback para blueBans/redBans (estrutura enviada pelo backend)
      if (team === 'blue' && Array.isArray(pickBanData?.blueBans)) {
        const bans = pickBanData.blueBans.map((championId: any) => ({
          champion: { id: championId, name: this.getChampionNameById(championId) },
          championName: this.getChampionNameById(championId),
          championId: championId
        }));
        if (bans.length > 0) {
          logGameInProgress(`✅ [GameInProgress] Bans do backend encontrados para time ${team}:`, bans);
          this.cachedTeamBans.set(team, bans);
          return bans;
        }
      } else if (team === 'red' && Array.isArray(pickBanData?.redBans)) {
        const bans = pickBanData.redBans.map((championId: any) => ({
          champion: { id: championId, name: this.getChampionNameById(championId) },
          championName: this.getChampionNameById(championId),
          championId: championId
        }));
        if (bans.length > 0) {
          logGameInProgress(`✅ [GameInProgress] Bans do backend encontrados para time ${team}:`, bans);
          this.cachedTeamBans.set(team, bans);
          return bans;
        }
      }


      logGameInProgress(`⚠️ [GameInProgress] Nenhum ban encontrado para time ${team}`);
      const emptyResult: any[] = [];
      // ✅ CACHE: Armazenar resultado vazio
      this.cachedTeamBans.set(team, emptyResult);
      return emptyResult;
    } catch (error) {
      logGameInProgress('❌ [GameInProgress] Erro ao obter bans do time:', error);
      const emptyResult: any[] = [];
      this.cachedTeamBans.set(team, emptyResult);
      return emptyResult;
    }
  }

  // ✅ NOVO: Método para obter picks dos times
  getTeamPicks(team: TeamColor): any[] {
    // ✅ CACHE: Retornar do cache se disponível
    if (this.cachedTeamPicks.has(team)) {
      return this.cachedTeamPicks.get(team)!;
    }

    const normalizedPickBan2 = (this as any)._normalizedPickBanData;
    const data2 = this.gameData();
    const hasPickBan2 = !!(normalizedPickBan2 || data2?.pickBanData);
    if (!hasPickBan2) {
      const emptyResult: any[] = [];
      this.cachedTeamPicks.set(team, emptyResult);
      return emptyResult;
    }

    try {
      const pickBanData = normalizedPickBan2 || data2?.pickBanData;

      // ✅ CORREÇÃO: Extrair picks das phases (estrutura correta)
      if (Array.isArray(pickBanData?.phases)) {
        const teamPicks = pickBanData.phases
          .filter((phase: any) =>
            phase.action === 'pick' &&
            phase.team === team &&
            phase.champion &&
            phase.locked
          )
          .map((phase: any) => ({
            champion: phase.champion,
            championName: phase.champion?.name,
            championId: phase.champion?.id,
            player: phase.playerName || phase.player
          }));

        if (teamPicks.length > 0) {
          this.cachedTeamPicks.set(team, teamPicks);
          return teamPicks;
        }
        // Se fases não possuem campeões preenchidos, seguir com fallbacks
      }

      // ✅ FALLBACK: Verificar estrutura alternativa para dados de partida real
      if (team === 'blue' && pickBanData?.team1Picks) {
        const picks = (pickBanData.team1Picks || []).map((p: any) => ({
          champion: p.champion || (p.championId != null ? { id: p.championId, name: this.getChampionNameById(p.championId) } : undefined),
          championName: p.champion?.name || p.championName || (p.championId != null ? this.getChampionNameById(p.championId) : undefined),
          championId: p.champion?.id ?? p.championId,
          player: p.playerName || p.player
        }));
        if (picks.length > 0) {
          this.cachedTeamPicks.set(team, picks);
          return picks;
        }
      } else if (team === 'red' && pickBanData?.team2Picks) {
        const picks = (pickBanData.team2Picks || []).map((p: any) => ({
          champion: p.champion || (p.championId != null ? { id: p.championId, name: this.getChampionNameById(p.championId) } : undefined),
          championName: p.champion?.name || p.championName || (p.championId != null ? this.getChampionNameById(p.championId) : undefined),
          championId: p.champion?.id ?? p.championId,
          player: p.playerName || p.player
        }));
        if (picks.length > 0) {
          this.cachedTeamPicks.set(team, picks);
          return picks;
        }
      }

      // ✅ NOVO: Fallback via actions (se existir)
      if (Array.isArray(pickBanData?.actions)) {
        const normalizeTeam = (t: any): TeamColor | null => {
          if (t === 'blue' || t === 'red') return t;
          const n = typeof t === 'string' ? parseInt(t, 10) : t;
          if (n === 1 || n === 100) return 'blue';
          if (n === 2 || n === 200) return 'red';
          return null;
        };
        const picks = pickBanData.actions
          .filter((a: any) => (a.action === 'pick' || a.type === 'pick') && normalizeTeam(a.team) === team && (a.locked || a.completed || a.done || a.championId != null || a.champion))
          .map((a: any) => {
            const id = a.champion?.id ?? a.championId;
            const name = a.champion?.name ?? (id != null ? this.getChampionNameById(id) : undefined);
            return {
              champion: a.champion || (id != null ? { id, name } : undefined),
              championName: name,
              championId: id,
              player: a.playerName || a.player
            };
          });
        if (picks.length > 0) {
          this.cachedTeamPicks.set(team, picks);
          return picks;
        }
      }

      // ✅ NOVO: Verificar estrutura de dados da partida real (Riot API)
      if (Array.isArray(pickBanData?.picks)) {
        const teamId = team === 'blue' ? 100 : 200;
        const teamPicks = pickBanData.picks
          .filter((pick: any) => pick.teamId === teamId)
          .map((pick: any) => ({
            champion: { id: pick.championId, name: this.getChampionNameById(pick.championId) },
            championName: this.getChampionNameById(pick.championId),
            championId: pick.championId,
            player: pick.playerName || pick.summonerName
          }));

        this.cachedTeamPicks.set(team, teamPicks);
        return teamPicks;
      }

      const emptyResult: any[] = [];
      this.cachedTeamPicks.set(team, emptyResult);
      return emptyResult;
    } catch (error) {
      logGameInProgress('❌ [GameInProgress] Erro ao obter picks do time:', error);
      const emptyResult: any[] = [];
      this.cachedTeamPicks.set(team, emptyResult);
      return emptyResult;
    }
  }

  // ✅ NOVO: Método para obter ícone da lane
  getLaneIcon(lane: string): string {
    const laneIcons: { [key: string]: string } = {
      'top': '⚔️',
      'jungle': '🌲',
      'mid': '🔮',
      'adc': '🏹',
      'bot': '🏹',      // ✅ CORRIGIDO: Adicionar "bot" como alias de "adc"
      'bottom': '🏹',   // ✅ CORRIGIDO: Adicionar "bottom" como alias de "adc"
      'support': '🛡️',
      'fill': '❓'
    };

    return laneIcons[lane?.toLowerCase()] || '❓';
  }

  // ✅ NOVO: Método para formatar nome da lane
  getLaneName(lane: string): string {
    const laneNames: { [key: string]: string } = {
      'top': 'Topo',
      'jungle': 'Selva',
      'mid': 'Meio',
      'adc': 'Atirador',
      'bot': 'Atirador',
      'bottom': 'Atirador',
      'support': 'Suporte',
      'fill': 'Autofill'
    };

    return laneNames[lane?.toLowerCase()] || lane || 'Autofill';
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
   * ✅ NOVO: Abre o modal de espectadores
   */
  openSpectatorsModal(): void {
    console.log('[GameInProgress] Abrindo modal de espectadores');
    this.showSpectatorsModal.set(true);
  }

  /**
   * ✅ NOVO: Fecha o modal de espectadores
   */
  closeSpectatorsModal(): void {
    console.log('[GameInProgress] Fechando modal de espectadores');
    this.showSpectatorsModal.set(false);
  }

  /**
   * ✅ NOVO: Envia acknowledgment ao backend que o jogador JÁ ESTÁ vendo o game
   * Permite que o backend pare de enviar retry para este jogador
   */
  private sendGameAcknowledgment(): void {
    try {
      const data = this.gameData();
      if (!data?.matchId && !data?.id) {
        logGameInProgress('⚠️ Sem matchId para enviar acknowledgment');
        return;
      }

      const matchId = data.matchId || data.id;
      const playerName = this.summonerName;

      if (!playerName) {
        logGameInProgress('⚠️ Sem playerName para enviar acknowledgment');
        return;
      }

      const ackData = {
        type: 'game_acknowledged',
        matchId: matchId,
        playerName: playerName
      };

      logGameInProgress('📤 [GameInProgress] Enviando acknowledgment:', ackData);
      this.apiService.sendWebSocketMessage(ackData);

    } catch (error) {
      logGameInProgress('❌ Erro ao enviar game acknowledgment:', error);
    }
  }

  // ✅ NOVO: Métodos para status e identificação dos jogadores

  /**
   * Identifica o usuário atual via LCU
   */
  private identifyCurrentUser(): void {
    const player = this.currentPlayer();
    if (player) {
      console.log('🔍 [GameInProgress] Usuário atual identificado via LCU:', {
        displayName: player.displayName,
        summonerName: player.summonerName,
        gameName: player.gameName,
        tagLine: player.tagLine
      });

      this.markCurrentUserInPlayers(player);
    } else {
      console.log('⚠️ [GameInProgress] Usuário atual não disponível via LCU');
    }
  }

  /**
   * Marca o jogador atual nos dados da partida
   */
  private markCurrentUserInPlayers(currentUser: any): void {
    const data = this.gameData();
    if (!data) return;

    const allPlayers = [
      ...(data.team1 || []),
      ...(data.team2 || [])
    ];

    allPlayers.forEach(player => {
      if (this.isPlayerCurrentUser(player, currentUser)) {
        player.isCurrentUser = true;
        console.log('✅ [GameInProgress] Jogador marcado como usuário atual:', player.summonerName);
      }
    });
  }

  /**
   * Verifica se um jogador é o usuário atual baseado nos dados do LCU
   */
  private isPlayerCurrentUser(player: any, currentUser: any): boolean {
    return sameName(fullName(player), fullName(currentUser));
  }

  /**
   * Verifica se um jogador é o usuário atual (para uso no template)
   */
  isCurrentUser(player: any): boolean {
    return player?.isCurrentUser === true;
  }

  /**
   * Obtém o status de votação de um jogador
   */
  getPlayerVoteStatus(summonerName: string): 'pending' | 'voted' {
    // ✅ CORREÇÃO: Apenas pending ou voted (sem declined/timeout)
    const data = this.gameData();
    const allPlayers = [
      ...(data?.team1 || []),
      ...(data?.team2 || [])
    ];

    const player = allPlayers.find(p => p.summonerName === summonerName);
    return player?.voteStatus || 'pending';
  }

  /**
   * Obtém o ícone de status de votação
   */
  getVoteStatusIcon(player: any): string {
    const status = this.getPlayerVoteStatus(player.summonerName);
    switch (status) {
      case 'voted': return '✅';
      case 'pending': return '⏳';
      default: return '⏳';
    }
  }

  /** Quem informou o jogo do LoL (E437). O app antigo manda só o número, sem ler o resultado (E475). */
  getVoteStatusLabel(player: any): string {
    if (this.getPlayerVoteStatus(player.summonerName) === 'voted') return 'Já informou o jogo do LoL';
    return this.reportsUnknown ? this.unknownReportsText : 'Ainda não informou o jogo do LoL';
  }

  /**
   * Obtém a classe CSS para o status de votação
   */
  getVoteStatusClass(player: any): string {
    const status = this.getPlayerVoteStatus(player.summonerName);
    return `vote-status-${status}`;
  }

  /**
   * Obtém contagem de votos
   */
  getVoteCount(): { voted: number; total: number } {
    let voted = 0;
    const data = this.gameData();
    if (!data) return { voted: 0, total: 0 };

    const allPlayers = [
      ...(data.team1 || []),
      ...(data.team2 || [])
    ];

    allPlayers.forEach(player => {
      if (player.voteStatus === 'voted') {
        voted++;
      }
    });

    return {
      voted,
      total: allPlayers.length
    };
  }

  /**
   * Verifica se todos os jogadores votaram
   */
  haveAllPlayersVoted(): boolean {
    const count = this.getVoteCount();
    return count.voted === count.total;
  }

  /**
   * Obtém progresso de votação em porcentagem
   */
  getVoteProgress(): number {
    const count = this.getVoteCount();
    if (count.total === 0) return 0;
    return Math.round((count.voted / count.total) * 100);
  }

  // ✅ NOVO: Métodos WebSocket para atualizações de votação em tempo real

  /**
   * ✅ NOVO: Configura observables do ElectronEventsService (mesma técnica do draft confirmation)
   */
  private setupVoteObservables(): void {
    // ✅ Listener para progresso de votação via Observable
    this.subscriptions.push(
      this.electronEvents.matchVoteProgress$.subscribe((data: any) => {
        if (data && data.matchId === this.matchId) {
          console.log('📊📊📊 [matchVoteProgress$] PROGRESSO RECEBIDO via ElectronEventsService!', {
            matchId: data.matchId,
            votedCount: data.votedCount,
            totalPlayers: data.totalPlayers
          });
          this.handleVoteProgress(data);
          this.cdr.markForCheck();
          this.cdr.detectChanges();
        }
      })
    );

    // ✅ Listener para atualizações individuais de votação via Observable
    this.subscriptions.push(
      this.electronEvents.matchVoteUpdate$.subscribe((data: any) => {
        if (data && data.matchId === this.matchId) {
          console.log('📊📊📊 [matchVoteUpdate$] ATUALIZAÇÃO RECEBIDA via ElectronEventsService!', data);
          this.handleVoteUpdate(data);
          this.cdr.markForCheck();
          this.cdr.detectChanges();
        }
      })
    );

    logGameInProgress('✅ [GameInProgress] Observables de votação configurados (mesma técnica do draft)');
  }

  /**
   * Configura os listeners WebSocket para atualizações de votação (LEGADO - manter para compatibilidade)
   */
  private setupVoteWebSocketListeners(): void {
    // ✅ MANTIDO: Para compatibilidade, mas observables são a fonte principal agora
    if (this.voteWsSubscription) {
      this.voteWsSubscription.unsubscribe();
    }

    // ✅ NOVO: Escutar eventos customizados do app.ts (fallback)
    document.addEventListener('matchVoteProgress', this.handleVoteProgressEvent);
    document.addEventListener('matchVoteUpdate', this.handleVoteUpdateEvent);

    this.voteWsSubscription = this.apiService.onWebSocketMessage().subscribe({
      next: (message: any) => {
        const { type, data } = message;

        if (type === 'match_vote_progress') {
          this.handleVoteProgress(data);
        } else if (type === 'match_vote_update') {
          this.handleVoteUpdate(data);
        }
      },
      error: (error: any) => {
        console.error('❌ [GameInProgress] Erro no WebSocket de votação:', error);
      }
    });

    console.log('🔌 [GameInProgress] WebSocket listeners de votação configurados (legado)');
  }

  /**
   * Limpa os listeners WebSocket de votação
   */
  private cleanupVoteWebSocketListeners(): void {
    if (this.voteWsSubscription) {
      this.voteWsSubscription.unsubscribe();
      this.voteWsSubscription = undefined;
      console.log('🔌 [GameInProgress] WebSocket listeners de votação limpos');
    }

    // ✅ NOVO: Remover listeners customizados
    document.removeEventListener('matchVoteProgress', this.handleVoteProgressEvent);
    document.removeEventListener('matchVoteUpdate', this.handleVoteUpdateEvent);
  }

  // ✅ NOVO: Métodos para lidar com eventos customizados
  private readonly handleVoteProgressEvent = (event: any): void => {
    console.log('📊 [GameInProgress] Evento customizado de progresso recebido:', event.detail);
    this.handleVoteProgress(event.detail);
  };

  private readonly handleVoteUpdateEvent = (event: any): void => {
    console.log('📊 [GameInProgress] Evento customizado de atualização recebido:', event.detail);
    this.handleVoteUpdate(event.detail);
  };

  /**
   * Manipula atualizações de progresso de votação
   */
  private handleVoteProgress(data: any): void {
    console.log('🗳️ [GameInProgress] Progresso de votação recebido:', data);
    this.applyDecisionVotes(data?.matchId, data?.decisionVotes);

    if (data.votedPlayers && Array.isArray(data.votedPlayers)) {
      if (Number(data.matchId) === Number(this.matchId)) this.heard.set(Number(data.matchId));
      // ✅ CORREÇÃO: Usar mesma técnica do draft - buscar nos dados dos jogadores
      const gameData = this.gameData();
      const allPlayers = [
        ...(gameData?.team1 || []),
        ...(gameData?.team2 || [])
      ];

      console.log(`🗳️ [GameInProgress] Processando ${data.votedPlayers.length} votos para ${allPlayers.length} jogadores`);
      console.log(`🗳️ [GameInProgress] Jogadores disponíveis:`, allPlayers.map(p => p.summonerName));
      console.log(`🗳️ [GameInProgress] Jogadores que votaram:`, data.votedPlayers);

      // Atualizar status de todos os jogadores para 'pending' primeiro
      allPlayers.forEach(player => {
        player.voteStatus = 'pending';
        console.log(`🗳️ [GameInProgress] Resetando ${player.summonerName} para pending`);
      });

      // Marcar jogadores que votaram como 'voted'
      data.votedPlayers.forEach((votedPlayerName: string) => {
        const player = allPlayers.find(p =>
          nameKey(p.summonerName) === nameKey(votedPlayerName) ||
          (p.riotIdGameName && p.riotIdTagline && nameKey(`${p.riotIdGameName}#${p.riotIdTagline}`) === nameKey(votedPlayerName))
        );

        if (player) {
          player.voteStatus = 'voted';
          player.votedAt = new Date().toISOString();
          if (data.winnerTeam || data.winner) {
            player.votedFor = data.winnerTeam || data.winner;
          }
          console.log('✅ [GameInProgress] Jogador votou:', player.summonerName, 'Status:', player.voteStatus);
        } else {
          console.log('⚠️ [GameInProgress] Jogador não encontrado:', votedPlayerName);
        }
      });

      // Atualizar contadores usando signals
      this.votedCount.set(data.votedCount || 0);
      this.totalPlayers.set(data.totalPlayers || 10);

      console.log(`🗳️ [GameInProgress] Atualizado: ${this.votedCount()}/${this.totalPlayers()} votaram`);
      console.log(`🗳️ [GameInProgress] Progresso: ${this.getVoteProgress()}%`);
      console.log(`🗳️ [GameInProgress] Status final dos jogadores:`, allPlayers.map(p => ({ name: p.summonerName, status: p.voteStatus })));

      // ✅ NOVO: Forçar detecção de mudanças
      this.cdr.markForCheck();
      setTimeout(() => {
        console.log(`🔄 [GameInProgress] Re-check progresso: ${this.getVoteProgress()}%`);
        console.log(`🔄 [GameInProgress] Re-check contagem: ${this.getVoteCount().voted}/${this.getVoteCount().total}`);
      }, 100);
    } else {
      console.log('⚠️ [GameInProgress] Dados de votação inválidos:', data);
    }
  }

  /**
   * Manipula atualizações individuais de votação
   */
  private handleVoteUpdate(data: any): void {
    console.log('🔄 [GameInProgress] Atualização de votação recebida:', data);

    if (data.playerName && data.status) {
      const gameData = this.gameData();
      const allPlayers = [
        ...(gameData?.team1 || []),
        ...(gameData?.team2 || [])
      ];

      const player = allPlayers.find(p => p.summonerName === data.playerName);
      if (player) {
        // ✅ CORREÇÃO: Apenas 'pending' ou 'voted'
        player.voteStatus = data.status === 'voted' ? 'voted' : 'pending';
        if (data.status === 'voted') {
          player.votedAt = new Date().toISOString();
          player.votedFor = data.votedFor;
        }
        console.log(`🔄 [GameInProgress] Status atualizado para ${data.playerName}: ${player.voteStatus}`);
        // ✅ NOVO: Forçar detecção de mudanças
        this.cdr.markForCheck();
      }
    }
  }

  /**
   * Reseta o status de votação de todos os jogadores para 'pending'
   */
  private resetAllVoteStatuses(): void {
    const data = this.gameData();
    if (!data) return;

    const allPlayers = [
      ...(data.team1 || []),
      ...(data.team2 || [])
    ];

    allPlayers.forEach(player => {
      // ✅ CORREÇÃO: Usar mesma técnica do draft - definir no player.voteStatus
      player.voteStatus = 'pending';
      console.log(`🗳️ [GameInProgress] Resetando ${player.summonerName} para pending`);
    });
  }
}

