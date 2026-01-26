// Match History Component
// Migrated from match-history.html

import { useMatchHistory } from '../hooks/useMatchHistory';
import * as S from './MatchHistory.styles';
// import { getChampionIconUrl, getItemIconUrl } from '@/shared/utils/assets'; // Need to ensure these exist or create them

// Helpers for assets (mock for now if update needed later)
const getChampionImg = (name: string | number) => `https://ddragon.leagueoflegends.com/cdn/13.24.1/img/champion/${name}.png`;
const getItemImg = (id: number) => `https://ddragon.leagueoflegends.com/cdn/13.24.1/img/item/${id}.png`;

export function MatchHistory() {
    const {
        activeTab,
        setActiveTab,
        currentMatches,
        stats,
        isLoading,
        error,
        toggleMatch,
        isExpanded,
        loadMore,
        hasMore,
        currentPlayer
    } = useMatchHistory();

    // const getLaneIcon = (lane: string) => {
    //     // Basic mapping, can be improved with real icons
    //     const map: Record<string, string> = { TOP: '🛡️', JUNGLE: '🌲', MIDDLE: '⚡', BOTTOM: '🏹', SUPPORT: '💊' };
    //     return map[lane] || '❓';
    // };

    const getTimeAgo = (date: Date | string) => {
        const d = new Date(date);
        const now = new Date();
        const diff = Math.floor((now.getTime() - d.getTime()) / 60000); // minutes
        if (diff < 60) return `${diff}m atrás`;
        const hours = Math.floor(diff / 60);
        if (hours < 24) return `${hours}h atrás`;
        return `${Math.floor(hours / 24)}d atrás`;
    };

    const formatDuration = (seconds: number) => {
        const m = Math.floor(seconds / 60);
        const s = seconds % 60;
        return `${m}m ${s}s`;
    };

    return (
        <S.Container>
            <S.Header>
                <h2>📊 Histórico de Partidas</h2>

                <S.TabsContainer>
                    <S.TabsNav>
                        <S.TabButton $active={activeTab === 'riot'} onClick={() => setActiveTab('riot')}>
                            🏆 Riot LCU
                        </S.TabButton>
                        <S.TabButton $active={activeTab === 'custom'} onClick={() => setActiveTab('custom')}>
                            🎮 Partidas Customizadas
                        </S.TabButton>
                    </S.TabsNav>

                    {stats.totalMatches > 0 && (
                        <S.StatSummary>
                            <span>{stats.totalMatches} partidas</span>
                            <span>{stats.winRate.toFixed(1)}% vitórias</span>
                            <span>{stats.averageKDA} KDA</span>
                        </S.StatSummary>
                    )}
                </S.TabsContainer>
            </S.Header>

            {isLoading && <div>Carregando...</div>}

            {error && (
                <div style={{ textAlign: 'center', padding: 20 }}>
                    <h3>Erro ao carregar histórico</h3>
                    {/* <p>{error.message}</p> */}
                </div>
            )}

            {!isLoading && !error && currentMatches.length === 0 && (
                <div style={{ textAlign: 'center', padding: 20, fontStyle: 'italic' }}>
                    {activeTab === 'riot' ? 'Nenhuma partida ranqueada encontrada.' : 'Nenhuma partida customizada encontrada.'}
                </div>
            )}

            <S.MatchList>
                {currentMatches.map(match => {
                    const isWin = match.playerStats?.isWin;
                    const expanded = isExpanded(match.id);

                    return (
                        <div key={match.id}>
                            <S.MatchItem $win={isWin} $loss={!isWin}>
                                {/* Result Indicator */}
                                <S.ResultIndicator $win={isWin}>
                                    {isWin ? 'V' : 'D'}
                                </S.ResultIndicator>

                                {/* Match Type */}
                                <S.MatchResult>
                                    <S.MatchType>{activeTab === 'riot' ? match.gameMode : 'Custom'}</S.MatchType>
                                    <S.MatchDuration>{formatDuration(match.duration)}</S.MatchDuration>
                                    <div style={{ fontSize: 10, color: '#666' }}>{getTimeAgo(match.createdAt || new Date())}</div>
                                </S.MatchResult>

                                {/* Champion Info */}
                                <S.ChampionInfo>
                                    <S.ChampionIcon>
                                        <img src={getChampionImg(match.playerStats?.champion || '')} alt="" />
                                        <S.ChampionLevel>{match.playerStats?.championLevel}</S.ChampionLevel>
                                    </S.ChampionIcon>
                                    <S.ChampionDetails>
                                        <S.ChampionName>{match.playerStats?.champion}</S.ChampionName>
                                        <S.LaneName>{match.playerStats?.lane || match.playerStats?.assignedLane}</S.LaneName>
                                    </S.ChampionDetails>
                                </S.ChampionInfo>

                                {/* KDA */}
                                <S.KdaSection>
                                    <S.KdaStats>
                                        {match.playerStats?.kills ?? 0}/{match.playerStats?.deaths ?? 0}/{match.playerStats?.assists ?? 0}
                                    </S.KdaStats>
                                    <S.KdaRatio>
                                        {((match.playerStats?.kills ?? 0 + (match.playerStats?.assists ?? 0)) / Math.max(1, match.playerStats?.deaths ?? 1)).toFixed(2)} KDA
                                    </S.KdaRatio>
                                    <S.BadgeContainer>
                                        {match.playerStats?.firstBloodKill && <S.Badge $type="firstblood">FB</S.Badge>}
                                        {match.playerStats?.pentaKills && match.playerStats.pentaKills > 0 && <S.Badge $type="penta">PENTA</S.Badge>}
                                        {match.playerStats?.quadraKills && match.playerStats.quadraKills > 0 && <S.Badge $type="quadra">QUADRA</S.Badge>}
                                    </S.BadgeContainer>
                                </S.KdaSection>

                                {/* Items */}
                                <S.ItemsGrid>
                                    {match.playerStats?.items?.map((item, i) => (
                                        <S.ItemSlot key={i}>
                                            {item > 0 && <img src={getItemImg(item)} alt="" />}
                                        </S.ItemSlot>
                                    ))}
                                </S.ItemsGrid>

                                {/* LP/MMR Change */}
                                <S.LootChange $positive={(match.playerStats?.lpChange ?? 0) >= 0}>
                                    {(match.playerStats?.lpChange ?? 0) > 0 ? '+' : ''}{match.playerStats?.lpChange} LP
                                </S.LootChange>

                                {/* Actions */}
                                <S.MatchResult>
                                    <S.ExpandButton $expanded={expanded} onClick={() => toggleMatch(match.id)}>
                                        ▼
                                    </S.ExpandButton>
                                </S.MatchResult>
                            </S.MatchItem>

                            {/* Expanded Details */}
                            {expanded && (
                                <S.ExpandedDetails>
                                    <S.TeamContainer>
                                        {/* Team 1 (Blue) */}
                                        <S.TeamColumn>
                                            <S.TeamHeader $win={match.winner === 1}>
                                                Time Azul {match.winner === 1 ? '(Vitória)' : '(Derrota)'}
                                            </S.TeamHeader>
                                            {(match.team1 || []).map((p, i) => (
                                                <S.PlayerRow key={i} $isMe={p.puuid === currentPlayer?.puuid}>
                                                    <img src={getChampionImg(p.championName || '')} alt="" />
                                                    <div style={{ display: 'flex', flexDirection: 'column', flex: 1 }}>
                                                        <span style={{ color: p.puuid === currentPlayer?.puuid ? '#c89b3c' : '#ccc', fontWeight: 'bold' }}>
                                                            {p.summonerName}
                                                        </span>
                                                        <span style={{ fontSize: 10, color: '#666' }}>{p.championName}</span>
                                                    </div>
                                                    <S.KdaMinimal>
                                                        {p.kills ?? 0}/{p.deaths ?? 0}/{p.assists ?? 0}
                                                    </S.KdaMinimal>
                                                </S.PlayerRow>
                                            ))}
                                        </S.TeamColumn>

                                        {/* Team 2 (Red) */}
                                        <S.TeamColumn>
                                            <S.TeamHeader $win={match.winner === 2}>
                                                Time Vermelho {match.winner === 2 ? '(Vitória)' : '(Derrota)'}
                                            </S.TeamHeader>
                                            {(match.team2 || []).map((p, i) => (
                                                <S.PlayerRow key={i} $isMe={p.puuid === currentPlayer?.puuid}>
                                                    <img src={getChampionImg(p.championName || '')} alt="" />
                                                    <div style={{ display: 'flex', flexDirection: 'column', flex: 1 }}>
                                                        <span style={{ color: p.puuid === currentPlayer?.puuid ? '#c89b3c' : '#ccc', fontWeight: 'bold' }}>
                                                            {p.summonerName}
                                                        </span>
                                                        <span style={{ fontSize: 10, color: '#666' }}>{p.championName}</span>
                                                    </div>
                                                    <S.KdaMinimal>
                                                        {p.kills ?? 0}/{p.deaths ?? 0}/{p.assists ?? 0}
                                                    </S.KdaMinimal>
                                                </S.PlayerRow>
                                            ))}
                                        </S.TeamColumn>
                                    </S.TeamContainer>
                                </S.ExpandedDetails>
                            )}
                        </div>
                    );
                })}

                {hasMore && (
                    <S.LoadMoreButton onClick={loadMore}>
                        Carregar Mais
                    </S.LoadMoreButton>
                )}
            </S.MatchList>
        </S.Container>
    );
}
