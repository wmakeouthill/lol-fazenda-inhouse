// Shared interfaces for League of Legends Matchmaking App
// Migrated from Angular frontend/src/app/interfaces.ts

export interface Player {
    id: number;
    summonerName: string;
    displayName?: string; // Nome completo formatado (gameName#tagLine)
    gameName?: string;  // Nome do Riot ID (sem tag)
    summonerId?: string;
    puuid?: string;
    tagLine?: string;
    profileIconId?: string | number;
    summonerLevel?: number;
    currentMMR: number;
    mmr?: number; // Alias para currentMMR
    customLp?: number; // LP customizado
    region: string;
    rank?: PlayerRank;
    wins?: number;
    losses?: number;
    lastMatchDate?: Date;
    registeredAt?: string; // Data de registro do jogador
    updatedAt?: string; // Data da última atualização
    rankedData?: RankedData;
}

export interface PlayerRank {
    tier: string;
    rank: string;
    display: string;
    lp?: number;
}

export interface RankedData {
    soloQueue?: QueueRankData;
    flexQueue?: QueueRankData;
}

export interface QueueRankData {
    tier: string;
    rank: string;
    lp: number;
    wins: number;
    losses: number;
}

export interface QueueStatus {
    playersInQueue: number;
    averageWaitTime: number;
    estimatedMatchTime?: number;
    isActive?: boolean;
    yourPosition?: number;
    playersInQueueList?: QueuedPlayerInfo[]; // Lista dos jogadores na fila
    recentActivities?: QueueActivity[]; // Atividades recentes
    isCurrentPlayerInQueue?: boolean; // Indica se o usuário atual está na fila
    activeMatches?: number;
    queuedPlayers?: Player[];
}

export interface QueuedPlayerInfo {
    summonerName: string;
    tagLine?: string;
    primaryLane: string;
    secondaryLane: string;
    primaryLaneDisplay: string;
    secondaryLaneDisplay: string;
    mmr: number;
    queuePosition: number;
    joinTime: string; // ISO string
    isCurrentPlayer?: boolean; // Indica se este é o jogador atual
}

export interface QueueActivity {
    id: string;
    timestamp: Date;
    type: 'player_joined' | 'player_left' | 'match_created' | 'system_update' | 'queue_cleared';
    message: string;
    playerName?: string;
    playerTag?: string;
    lane?: string;
}

export interface Lane {
    id: string;
    name: string;
    icon: string;
    description: string;
}

export interface QueuePreferences {
    primaryLane: string;
    secondaryLane: string;
}

export interface LCUStatus {
    isConnected: boolean;
    summoner?: LCUSummoner;
    gameflowPhase?: string;
    lobby?: LCULobby;
}

export interface LCUSummoner {
    displayName: string;
    gameName: string;
    tagLine: string;
    puuid: string;
    summonerId: number;
    profileIconId: number;
    summonerLevel: number;
}

export interface LCULobby {
    gameMode: string;
    isCustomGame: boolean;
    members: LCULobbyMember[];
}

export interface LCULobbyMember {
    summonerId: number;
    summonerName: string;
    isOwner: boolean;
}

// ✅ ESTRUTURA UNIFICADA: Backend envia estrutura hierárquica moderna
export interface UnifiedTeamPlayer {
    playerId: number;
    summonerName: string;
    gameName?: string;
    tagLine?: string;
    mmr: number;
    customLp?: number;
    profileIconId?: number;
    teamIndex: number;
    assignedLane: string;
    primaryLane?: string;
    secondaryLane?: string;
    isAutofill?: boolean;
    laneBadge?: 'primary' | 'secondary' | 'autofill';
    acceptanceStatus?: number | 'pending' | 'accepted' | 'declined' | 'timeout';
    hasAccepted?: boolean;
    championId?: number;
    championName?: string;
    puuid?: string;
    kills?: number;
    deaths?: number;
    assists?: number;

    // Campos UI adicionados dinamicamente no frontend
    id?: number; // Alias para playerId
    riotIdGameName?: string; // Alias para gameName
    riotIdTagline?: string; // Alias para tagLine
    acceptedAt?: string; // ISO timestamp quando aceitou
    isCurrentUser?: boolean; // Se é o usuário logado via LCU
}

export interface UnifiedTeam {
    name: string;
    side: 'blue' | 'red';
    players: UnifiedTeamPlayer[];
}

export interface UnifiedTeams {
    blue: UnifiedTeam;
    red: UnifiedTeam;
}

export interface MatchFound {
    matchId: number;
    teams: UnifiedTeams;
    team1?: UnifiedTeamPlayer[]; // Mantido para compatibilidade temporária
    team2?: UnifiedTeamPlayer[]; // Mantido para compatibilidade temporária
    phase: 'match_found' | 'draft' | 'in_game' | 'post_game';
    averageMmrTeam1?: number;
    averageMmrTeam2?: number;
    timeoutSeconds?: number;
    acceptedCount?: number;
    totalPlayers?: number;

    // Campos UI adicionados dinamicamente no frontend
    playerSide?: 'blue' | 'red';
    acceptanceTimer?: number;
    acceptTimeout?: number;
    averageMMR?: {
        yourTeam: number;
        enemyTeam: number;
    };
    teammates?: UnifiedTeamPlayer[];
    enemies?: UnifiedTeamPlayer[];
    estimatedGameDuration?: number;
}

export interface Notification {
    id: string;
    type: 'success' | 'error' | 'warning' | 'info';
    title: string;
    message: string;
    timestamp: Date;
    isRead?: boolean;
    isVisible?: boolean;
    isHiding?: boolean;
    autoHideTimeout?: number;
}

export interface CurrentGame {
    session: GameSession;
    phase: string;
    isInGame: boolean;
}

export interface GameSession {
    matchId: number;
    teams: UnifiedTeams;
    phase: string;
    startTime?: string;
}

export interface Match {
    id: number;
    createdAt?: Date;
    timestamp?: number;
    duration: number;
    teams?: UnifiedTeams;
    team1?: UnifiedTeamPlayer[];
    team2?: UnifiedTeamPlayer[];
    winner?: number;
    averageMMR1?: number;
    averageMMR2?: number;
    isVictory?: boolean;
    mmrChange?: number;
    gameMode?: string;

    // Propriedades adicionais para exibição no dashboard
    champion?: string;
    playerName?: string;
    kda?: string;

    // Dados expandidos da Riot API
    participants?: MatchParticipant[];
    riotTeams?: RiotTeam[];
    gameVersion?: string;
    mapId?: number;

    // Campos específicos para partidas customizadas
    player_lp_change?: number;
    player_mmr_change?: number;
    player_team?: number;
    player_won?: boolean;
    lp_changes?: Record<string, number>;
    participants_data?: MatchParticipant[];

    playerStats?: PlayerMatchStats;
}

export interface MatchParticipant {
    puuid: string;
    summonerName: string;
    championId: number;
    championName: string;
    teamId: number;
    kills: number;
    deaths: number;
    assists: number;
    goldEarned: number;
    totalDamageDealtToChampions: number;
    visionScore: number;
    items: number[];
    summoner1Id: number;
    summoner2Id: number;
    win: boolean;
}

export interface RiotTeam {
    teamId: number;
    win: boolean;
    bans: ChampionBan[];
    objectives: TeamObjectives;
}

export interface ChampionBan {
    championId: number;
    pickTurn: number;
}

export interface TeamObjectives {
    baron: ObjectiveStats;
    dragon: ObjectiveStats;
    tower: ObjectiveStats;
}

export interface ObjectiveStats {
    first: boolean;
    kills: number;
}

export interface PlayerMatchStats {
    champion: string;
    kills: number;
    deaths: number;
    assists: number;
    mmrChange: number;
    isWin: boolean;
    championLevel?: number;
    lane?: string;
    assignedLane?: string;
    firstBloodKill?: boolean;
    doubleKills?: number;
    tripleKills?: number;
    quadraKills?: number;
    pentaKills?: number;
    items?: number[];
    lpChange?: number;
    goldEarned?: number;
    totalDamageDealt?: number;
    totalDamageDealtToChampions?: number;
    totalDamageTaken?: number;
    totalMinionsKilled?: number;
    neutralMinionsKilled?: number;
    wardsPlaced?: number;
    wardsKilled?: number;
    visionScore?: number;
    summoner1Id?: number;
    summoner2Id?: number;
    perks?: MatchPerks;
}

export interface MatchPerks {
    primaryStyle: number;
    subStyle: number;
    perkIds: number[];
}

export interface RefreshPlayerResponse {
    success: boolean;
    player: Player | null;
    error?: string;
}

// Tipos para o sistema de Draft
export interface DraftState {
    matchId: number;
    phase: 'ban' | 'pick';
    currentTeam: 'blue' | 'red';
    currentPlayerIndex: number;
    timeRemaining: number;
    bans: DraftBans;
    picks: DraftPicks;
    isYourTurn: boolean;
}

export interface DraftBans {
    blue: number[];
    red: number[];
}

export interface DraftPicks {
    blue: DraftPick[];
    red: DraftPick[];
}

export interface DraftPick {
    playerId: number;
    championId: number;
    championName?: string;
    lane: string;
}

export interface Champion {
    id: number;
    key: string;
    name: string;
    title: string;
    image: string;
    tags: string[];
}

// Tipos para configurações
export interface AppSettings {
    soundEnabled: boolean;
    notificationsEnabled: boolean;
    autoAccept: boolean;
    language: string;
    theme: 'dark' | 'light' | 'cyberpunk';
}

// Tipos para API responses
export interface ApiResponse<T> {
    success: boolean;
    data?: T;
    error?: string;
    message?: string;
}

export interface PaginatedResponse<T> {
    items: T[];
    total: number;
    page: number;
    pageSize: number;
    totalPages: number;
}
