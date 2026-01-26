// Dashboard Component
// Migrated from Angular dashboard.html + dashboard.ts

import { useDashboard } from '../../hooks/useDashboard';
import { getProfileIconUrl, formatDuration, formatRelativeTime } from '@/shared/utils/formatters';
import type { DashboardProps } from '../../types/dashboard.types';
import * as S from './Dashboard.styles';

export function Dashboard({
    player,
    queueStatus,
    onJoinQueue,
    onViewHistory,
    onOpenSettings
}: DashboardProps) {
    const {
        stats,
        rankInfo,
        recentMatches,
        currentTip,
        isLoadingMatches,
        isLoadingCustomCount,
        matchHistoryError,
        loadRecentMatches,
    } = useDashboard(player);

    // No player state
    if (!player) {
        return (
            <S.Dashboard>
                <S.WelcomeNoPlayer>
                    <S.WelcomeContent>
                        <h1>🎮 LoL Matchmaking</h1>
                        <p>Configure seus dados para começar a usar o sistema</p>
                        <S.Button $variant="primary" onClick={onOpenSettings}>
                            <span>⚙️ Configurar Dados</span>
                        </S.Button>
                    </S.WelcomeContent>
                </S.WelcomeNoPlayer>
            </S.Dashboard>
        );
    }

    return (
        <S.Dashboard>
            {/* Hero Section */}
            <S.HeroSection>
                <S.HeroContent>
                    <S.PlayerAvatar>
                        <S.ProfileIcon
                            src={getProfileIconUrl(player.profileIconId ?? 29)}
                            alt="Profile Icon"
                            onError={(e) => {
                                (e.target as HTMLImageElement).src = getProfileIconUrl(29);
                            }}
                        />
                        {player.rank && (
                            <S.RankBadge $color={rankInfo.color}>
                                {player.rank.tier}
                            </S.RankBadge>
                        )}
                    </S.PlayerAvatar>

                    <S.PlayerInfoSection>
                        <h1>
                            Bem-vindo de volta, <S.Highlight>{player.summonerName}</S.Highlight>!
                        </h1>
                        <S.Subtitle>Pronto para dominar a Fenda do Invocador?</S.Subtitle>

                        <S.PlayerStatsRow>
                            {/* MMR */}
                            <S.StatPill>
                                <S.StatIcon>⚡</S.StatIcon>
                                <S.StatValue>{player.customLp || player.currentMMR || player.mmr || 'N/A'}</S.StatValue>
                                <S.StatLabel>MMR</S.StatLabel>
                            </S.StatPill>

                            {/* Solo Queue Rank */}
                            {rankInfo.soloQueue.hasRank && (
                                <S.StatPill>
                                    <S.StatIcon>🏆</S.StatIcon>
                                    <S.StatValue>{rankInfo.soloQueue.display}</S.StatValue>
                                    <S.StatLabel>Solo/Duo ({rankInfo.soloQueue.lp} LP)</S.StatLabel>
                                </S.StatPill>
                            )}

                            {/* Flex Rank */}
                            {rankInfo.flexQueue.hasRank && (
                                <S.StatPill>
                                    <S.StatIcon>🎖️</S.StatIcon>
                                    <S.StatValue>{rankInfo.flexQueue.display}</S.StatValue>
                                    <S.StatLabel>Flex ({rankInfo.flexQueue.lp} LP)</S.StatLabel>
                                </S.StatPill>
                            )}

                            {/* Unranked indicator */}
                            {!rankInfo.soloQueue.hasRank && !rankInfo.flexQueue.hasRank && (
                                <S.StatPill>
                                    <S.StatIcon>🥉</S.StatIcon>
                                    <S.StatValue>{rankInfo.status}</S.StatValue>
                                    <S.StatLabel>Ranking</S.StatLabel>
                                </S.StatPill>
                            )}

                            {/* Win Rate */}
                            <S.StatPill>
                                <S.StatIcon>📈</S.StatIcon>
                                <S.StatValue>{stats.winRate}%</S.StatValue>
                                <S.StatLabel>Taxa de Vitória</S.StatLabel>
                            </S.StatPill>

                            {/* Total Games */}
                            <S.StatPill>
                                <S.StatIcon>🎮</S.StatIcon>
                                <S.StatValue>{stats.totalGames}</S.StatValue>
                                <S.StatLabel>Jogos</S.StatLabel>
                            </S.StatPill>

                            {/* Custom Matches */}
                            <S.StatPill $variant="custom">
                                <S.StatIcon>🏟️</S.StatIcon>
                                <S.StatValue $loading={isLoadingCustomCount}>
                                    {isLoadingCustomCount ? '...' : stats.customMatchesCount}
                                </S.StatValue>
                                <S.StatLabel>Partidas Customizadas</S.StatLabel>
                            </S.StatPill>

                            {/* Level */}
                            {player.summonerLevel && (
                                <S.StatPill>
                                    <S.StatIcon>⭐</S.StatIcon>
                                    <S.StatValue>{player.summonerLevel}</S.StatValue>
                                    <S.StatLabel>Nível</S.StatLabel>
                                </S.StatPill>
                            )}
                        </S.PlayerStatsRow>
                    </S.PlayerInfoSection>
                </S.HeroContent>
            </S.HeroSection>

            {/* Quick Actions */}
            <S.QuickActionsSection>
                <S.SectionTitle>🚀 Ações Rápidas</S.SectionTitle>
                <S.ActionCards>
                    <S.ActionCard $variant="primary" onClick={onJoinQueue}>
                        <S.ActionIcon>⚔️</S.ActionIcon>
                        <S.ActionTitle>Entrar na Fila</S.ActionTitle>
                        <S.ActionDescription>Buscar partida 5v5 ranqueada</S.ActionDescription>
                        <S.ActionBadge>{queueStatus.playersInQueue} na fila</S.ActionBadge>
                    </S.ActionCard>

                    <S.ActionCard $variant="secondary" onClick={onViewHistory}>
                        <S.ActionIcon>📊</S.ActionIcon>
                        <S.ActionTitle>Ver Histórico</S.ActionTitle>
                        <S.ActionDescription>Analisar suas últimas partidas</S.ActionDescription>
                    </S.ActionCard>

                    <S.ActionCard $variant="tertiary" onClick={onOpenSettings}>
                        <S.ActionIcon>⚙️</S.ActionIcon>
                        <S.ActionTitle>Configurações</S.ActionTitle>
                        <S.ActionDescription>Ajustar preferências</S.ActionDescription>
                    </S.ActionCard>
                </S.ActionCards>
            </S.QuickActionsSection>

            {/* Queue Status */}
            <S.QueueStatusSection>
                <S.SectionTitle>📈 Status da Fila</S.SectionTitle>
                <S.StatusGrid>
                    <S.StatusCard>
                        <S.StatusIcon>👥</S.StatusIcon>
                        <S.StatusInfo>
                            <S.StatusValue>{queueStatus.playersInQueue}</S.StatusValue>
                            <S.StatusLabel>Jogadores na Fila</S.StatusLabel>
                        </S.StatusInfo>
                        <S.StatusTrend>📈</S.StatusTrend>
                    </S.StatusCard>

                    <S.StatusCard>
                        <S.StatusIcon>⏱️</S.StatusIcon>
                        <S.StatusInfo>
                            <S.StatusValue>
                                {queueStatus.averageWaitTime ? formatDuration(queueStatus.averageWaitTime) : 'Calculando...'}
                            </S.StatusValue>
                            <S.StatusLabel>Tempo Médio</S.StatusLabel>
                        </S.StatusInfo>
                        <S.StatusTrend>⏳</S.StatusTrend>
                    </S.StatusCard>

                    <S.StatusCard>
                        <S.StatusIcon>🎯</S.StatusIcon>
                        <S.StatusInfo>
                            <S.StatusValue>
                                {formatDuration(queueStatus.estimatedMatchTime || 0)}
                            </S.StatusValue>
                            <S.StatusLabel>Próxima Partida</S.StatusLabel>
                        </S.StatusInfo>
                        <S.StatusTrend>🔮</S.StatusTrend>
                    </S.StatusCard>

                    <S.StatusCard $active={queueStatus.isActive}>
                        <S.StatusIcon>🌐</S.StatusIcon>
                        <S.StatusInfo>
                            <S.StatusValue>{queueStatus.isActive ? 'Ativo' : 'Inativo'}</S.StatusValue>
                            <S.StatusLabel>Sistema</S.StatusLabel>
                        </S.StatusInfo>
                        <S.StatusTrend>{queueStatus.isActive ? '🟢' : '🔴'}</S.StatusTrend>
                    </S.StatusCard>
                </S.StatusGrid>
            </S.QueueStatusSection>

            {/* Recent Activity */}
            <S.RecentActivitySection>
                <S.SectionTitle>📈 Atividade Recente</S.SectionTitle>

                {/* Loading State */}
                {isLoadingMatches && (
                    <S.LoadingMatches>
                        <S.LoadingSpinner>⏳</S.LoadingSpinner>
                        <p>Carregando histórico de partidas...</p>
                    </S.LoadingMatches>
                )}

                {/* Error State */}
                {matchHistoryError && !isLoadingMatches && (
                    <S.MatchesError>
                        <S.ErrorIcon>⚠️</S.ErrorIcon>
                        <p>{matchHistoryError}</p>
                        <S.Button $variant="secondary" onClick={loadRecentMatches}>
                            Tentar Novamente
                        </S.Button>
                    </S.MatchesError>
                )}

                {/* Matches List */}
                {recentMatches.length > 0 && !isLoadingMatches && (
                    <S.RecentMatches>
                        {recentMatches.slice(0, 3).map((match) => (
                            <S.MatchItem key={match.id} $victory={match.isVictory}>
                                <S.MatchResult>
                                    <S.ResultIcon>{match.isVictory ? '🏆' : '💔'}</S.ResultIcon>
                                    <S.ResultText $victory={match.isVictory}>
                                        {match.isVictory ? 'Vitória' : 'Derrota'}
                                    </S.ResultText>
                                </S.MatchResult>

                                <S.MatchDetails>
                                    <S.MatchInfo>
                                        <S.MatchMode>{match.gameMode || 'Matchmaking'}</S.MatchMode>
                                        <S.MatchDuration>{formatDuration(match.duration)}</S.MatchDuration>
                                    </S.MatchInfo>

                                    {(match.champion || match.kda) && (
                                        <S.MatchChampion>
                                            {match.champion && <S.ChampionName>{match.champion}</S.ChampionName>}
                                            {match.kda && <S.KDA>{match.kda}</S.KDA>}
                                        </S.MatchChampion>
                                    )}
                                </S.MatchDetails>

                                {match.mmrChange != null && (
                                    <S.MatchMMR>
                                        <S.MMRChange $positive={(match.mmrChange || 0) > 0}>
                                            {(match.mmrChange || 0) > 0 ? '+' : ''}{match.mmrChange || 0}
                                        </S.MMRChange>
                                        <S.MMRLabel>MMR</S.MMRLabel>
                                    </S.MatchMMR>
                                )}

                                <S.MatchDate>
                                    {formatRelativeTime(match.timestamp || 0)}
                                </S.MatchDate>
                            </S.MatchItem>
                        ))}
                    </S.RecentMatches>
                )}

                {/* No matches state */}
                {recentMatches.length === 0 && !isLoadingMatches && !matchHistoryError && (
                    <S.NoMatches>
                        <S.NoMatchesIcon>🎮</S.NoMatchesIcon>
                        <p>Nenhuma partida recente encontrada</p>
                        <S.NoMatchesSubtitle>
                            Jogue algumas partidas para ver sua atividade aqui!
                        </S.NoMatchesSubtitle>
                    </S.NoMatches>
                )}

                {recentMatches.length > 0 && (
                    <S.ViewAllMatches>
                        <S.Button $variant="secondary" onClick={onViewHistory}>
                            Ver Todas as Partidas
                        </S.Button>
                    </S.ViewAllMatches>
                )}
            </S.RecentActivitySection>

            {/* Performance Stats */}
            <S.PerformanceSection>
                <S.SectionTitle>📊 Performance</S.SectionTitle>
                <S.PerformanceGrid>
                    <S.PerformanceCard>
                        <S.PerfHeader>
                            <S.PerfIcon>🔥</S.PerfIcon>
                            <S.PerfTitle>Sequência Atual</S.PerfTitle>
                        </S.PerfHeader>
                        <S.PerfValue>{stats.currentStreak}</S.PerfValue>
                        <S.PerfSubtitle>{stats.streakType}</S.PerfSubtitle>
                    </S.PerformanceCard>

                    <S.PerformanceCard>
                        <S.PerfHeader>
                            <S.PerfIcon>📈</S.PerfIcon>
                            <S.PerfTitle>MMR Mais Alto</S.PerfTitle>
                        </S.PerfHeader>
                        <S.PerfValue>{stats.highestMMR}</S.PerfValue>
                        <S.PerfSubtitle>Recorde pessoal</S.PerfSubtitle>
                    </S.PerformanceCard>

                    <S.PerformanceCard>
                        <S.PerfHeader>
                            <S.PerfIcon>🏆</S.PerfIcon>
                            <S.PerfTitle>Vitórias Hoje</S.PerfTitle>
                        </S.PerfHeader>
                        <S.PerfValue>{stats.todayWins}</S.PerfValue>
                        <S.PerfSubtitle>Últimas 24h</S.PerfSubtitle>
                    </S.PerformanceCard>

                    <S.PerformanceCard>
                        <S.PerfHeader>
                            <S.PerfIcon>⭐</S.PerfIcon>
                            <S.PerfTitle>Classificação</S.PerfTitle>
                        </S.PerfHeader>
                        <S.PerfValue>#{stats.leaderboardPosition || '-'}</S.PerfValue>
                        <S.PerfSubtitle>No ranking</S.PerfSubtitle>
                    </S.PerformanceCard>
                </S.PerformanceGrid>
            </S.PerformanceSection>

            {/* Tips Section */}
            <S.TipsSection>
                <S.SectionTitle>💡 Dica do Dia</S.SectionTitle>
                <S.TipCard>
                    <S.TipIcon>🎯</S.TipIcon>
                    <S.TipContent>
                        <h3>{currentTip.title}</h3>
                        <p>{currentTip.description}</p>
                    </S.TipContent>
                </S.TipCard>
            </S.TipsSection>
        </S.Dashboard>
    );
}
