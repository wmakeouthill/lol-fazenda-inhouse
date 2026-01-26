// Queue Component
// Migrated from Queue.html

import { useQueue } from '../../hooks/useQueue';
import { LaneSelector } from '../LaneSelector/LaneSelector';
import * as S from './Queue.styles';
import { getProfileIconUrl } from '@/shared/utils/formatters';

// Helper icons
const ICONS = {
    DISCORD: '💬', // Placeholder for discord brand icon
    CLOCK: '⏱️',
    USERS: '👥',
    ACTIVITY: '⚡',
    CHECK: '✅',
    CROSS: '❌',
    SYNC: '🔄'
};

export function Queue() {
    const {
        // State
        queueStatus,
        isInQueue,
        currentPlayer,
        isDiscordConnected,
        discordUsers,
        activeTab,
        showLaneSelector,

        // Computed
        canJoinQueue,
        queueHealthColor,
        estimatedTimeText,
        timerDisplay,

        // Actions
        setActiveTab,
        setShowLaneSelector, // Close handler needs this
        handleJoinClick,
        handleConfirmJoin,
        handleLeaveClick,

        // Helpers
        checkPlayerOnDiscord
    } = useQueue();

    const getLaneIcon = (laneId: string) => {
        const icons: Record<string, string> = {
            'top': '⚔️', 'jungle': '🌲', 'mid': '⭐',
            'bot': '🏹', 'adc': '🏹', 'support': '🛡️',
            'fill': '🎲'
        };
        return icons[laneId] || '🎲';
    };

    const getLaneName = (laneId: string) => {
        const names: Record<string, string> = {
            'top': 'Topo', 'jungle': 'Selva', 'mid': 'Meio',
            'bot': 'Atirador', 'adc': 'Atirador', 'support': 'Suporte',
            'fill': 'Qualquer'
        };
        return names[laneId] || 'Qualquer';
    };

    return (
        <S.Container>
            {/* Header */}
            <S.Header>
                <h2>Fila Ranqueada 5v5</h2>
                <S.QueueStatus $color={queueHealthColor}>
                    <S.StatusIndicator $color={queueHealthColor} />
                    {queueStatus.isActive ? 'Sistema Online' : 'Sistema Offline'}
                </S.QueueStatus>

                <S.DiscordToggle>
                    <S.DiscordStatus $connected={isDiscordConnected}>
                        <i>{ICONS.DISCORD}</i>
                        <span>{isDiscordConnected ? 'Discord Conectado' : 'Discord Desconectado'}</span>
                    </S.DiscordStatus>
                    {currentPlayer?.displayName && (
                        <S.DiscordUser>
                            👤 {currentPlayer.displayName}
                        </S.DiscordUser>
                    )}
                </S.DiscordToggle>
            </S.Header>

            {/* Player Info */}
            {currentPlayer && (
                <S.PlayerInfoCard>
                    <S.PlayerAvatar>
                        <S.ProfileIcon
                            src={getProfileIconUrl(currentPlayer.profileIconId ?? 29)}
                            alt="Profile Icon"
                            onError={(e) => {
                                (e.target as HTMLImageElement).src = getProfileIconUrl(29);
                            }}
                        />
                        {currentPlayer.summonerLevel && (
                            <S.PlayerLevel>{currentPlayer.summonerLevel}</S.PlayerLevel>
                        )}
                    </S.PlayerAvatar>

                    <S.PlayerDetails>
                        <h3>
                            {currentPlayer.displayName || currentPlayer.summonerName}
                            {currentPlayer.tagLine && (
                                <S.PlayerTag>#{currentPlayer.tagLine}</S.PlayerTag>
                            )}
                        </h3>

                        <S.PlayerStats>
                            <S.MMRBadge>
                                {currentPlayer.customLp || currentPlayer.currentMMR || 'N/A'} MMR
                            </S.MMRBadge>
                            {currentPlayer.rank && (
                                <S.RankBadge>{currentPlayer.rank.display}</S.RankBadge>
                            )}
                            {(currentPlayer.wins !== undefined && currentPlayer.losses !== undefined) && (
                                <S.WinsLosses>
                                    {currentPlayer.wins}V / {currentPlayer.losses}D
                                </S.WinsLosses>
                            )}
                            {isInQueue && (
                                <S.QueueTime>
                                    {ICONS.CLOCK} {timerDisplay} na fila
                                </S.QueueTime>
                            )}
                        </S.PlayerStats>
                    </S.PlayerDetails>
                </S.PlayerInfoCard>
            )}

            {/* Queue Stats */}
            <S.QueueStats>
                <S.StatCard>
                    <S.StatIcon>{ICONS.USERS}</S.StatIcon>
                    <S.StatContent>
                        <S.StatNumber>{queueStatus.playersInQueue}</S.StatNumber>
                        <S.StatLabel>Na Fila</S.StatLabel>
                    </S.StatContent>
                </S.StatCard>

                <S.StatCard>
                    <S.StatIcon>{ICONS.CLOCK}</S.StatIcon>
                    <S.StatContent>
                        <S.StatNumber>{estimatedTimeText}</S.StatNumber>
                        <S.StatLabel>Tempo Estimado</S.StatLabel>
                    </S.StatContent>
                </S.StatCard>

                <S.StatCard>
                    <S.StatIcon>{ICONS.ACTIVITY}</S.StatIcon>
                    <S.StatContent>
                        <S.StatNumber>{queueStatus.averageWaitTime}s</S.StatNumber>
                        <S.StatLabel>Média de Espera</S.StatLabel>
                    </S.StatContent>
                </S.StatCard>
            </S.QueueStats>

            {/* Players Table Section */}
            <S.TableSection>
                <S.SectionHeader>
                    <h3>👥 Jogadores</h3>
                    <S.RefreshButton onClick={() => window.location.reload()}> {/* Simple reload for now */}
                        {ICONS.SYNC} <span>Atualizar</span>
                    </S.RefreshButton>
                </S.SectionHeader>

                <S.TableTabs>
                    <S.TabButton $active={activeTab === 'queue'} onClick={() => setActiveTab('queue')}>
                        {ICONS.USERS} <span>Na Fila ({queueStatus.playersInQueue})</span>
                    </S.TabButton>
                    <S.TabButton $active={activeTab === 'lobby'} onClick={() => setActiveTab('lobby')}>
                        {ICONS.DISCORD} <span>Lobby Discord ({discordUsers.length})</span>
                    </S.TabButton>
                    <S.TabButton $active={activeTab === 'all'} onClick={() => setActiveTab('all')}>
                        {ICONS.USERS} <span>Todos</span>
                    </S.TabButton>
                </S.TableTabs>

                <S.TableContainer>
                    {/* QUEUE TABLE HEADER */}
                    {(activeTab === 'queue' || activeTab === 'all') && (
                        <>
                            <S.TableHeader>
                                <S.ColPosition>#</S.ColPosition>
                                <S.ColPlayer>Jogador</S.ColPlayer>
                                <S.ColLanes>Lanes</S.ColLanes>
                                <S.ColMMR>MMR</S.ColMMR>
                                <S.ColTime>Tempo</S.ColTime>
                                <S.ColStatus>Status</S.ColStatus>
                            </S.TableHeader>

                            <S.TableBody>
                                {queueStatus.playersInQueueList?.map((player: any) => (
                                    <S.TableRow key={player.summonerName} $isCurrentPlayer={player.isCurrentPlayer}>
                                        <S.ColPosition>{player.queuePosition || '-'}</S.ColPosition>
                                        <S.ColPlayer>
                                            <S.PlayerName>{player.summonerName}</S.PlayerName>
                                            {player.tagLine && <S.PlayerTagLine>#{player.tagLine}</S.PlayerTagLine>}
                                        </S.ColPlayer>
                                        <S.ColLanes>
                                            <S.LaneDisplay>
                                                <span>{getLaneIcon(player.primaryLane)} {getLaneName(player.primaryLane)}</span>
                                                <span>•</span>
                                                <span>{getLaneIcon(player.secondaryLane)} {getLaneName(player.secondaryLane)}</span>
                                            </S.LaneDisplay>
                                        </S.ColLanes>
                                        <S.ColMMR>{player.mmr}</S.ColMMR>
                                        <S.ColTime>{/* TODO: Calculate Time */}</S.ColTime>
                                        <S.ColStatus>Na Fila</S.ColStatus>
                                    </S.TableRow>
                                ))}

                                {(!queueStatus.playersInQueueList || queueStatus.playersInQueueList.length === 0) && (
                                    <S.EmptyState>
                                        <i>{ICONS.USERS}</i>
                                        <p>Nenhum jogador na fila</p>
                                    </S.EmptyState>
                                )}
                            </S.TableBody>
                        </>
                    )}

                    {/* DISCORD TABLE (Simplified) */}
                    {activeTab === 'lobby' && (
                        <>
                            <S.TableHeader>
                                <S.ColPlayer>Jogador Discord</S.ColPlayer>
                                <S.ColPlayer>LoL Account</S.ColPlayer>
                                <S.ColStatus>Status</S.ColStatus>
                            </S.TableHeader>
                            <S.TableBody>
                                {discordUsers.map((user) => (
                                    <S.TableRow key={user.id} $hasLol={!!user.linkedNickname}>
                                        <S.ColPlayer>
                                            <S.PlayerName>{user.displayName || user.username}</S.PlayerName>
                                        </S.ColPlayer>
                                        <S.ColPlayer>
                                            {user.linkedNickname ? (
                                                typeof user.linkedNickname === 'string' ? user.linkedNickname :
                                                    `${user.linkedNickname.gameName}#${user.linkedNickname.tagLine}`
                                            ) : (
                                                <span style={{ opacity: 0.5 }}>Não vinculado</span>
                                            )}
                                        </S.ColPlayer>
                                        <S.ColStatus>
                                            {user.hasAppOpen ? 'Online' : 'Offline'}
                                        </S.ColStatus>
                                    </S.TableRow>
                                ))}
                                {discordUsers.length === 0 && (
                                    <S.EmptyState>
                                        <i>{ICONS.DISCORD}</i>
                                        <p>Nenhum usuário no canal Discord</p>
                                    </S.EmptyState>
                                )}
                            </S.TableBody>
                        </>
                    )}
                </S.TableContainer>
            </S.TableSection>

            {/* Action Area */}
            <S.QueueActionArea>
                {!isInQueue ? (
                    <>
                        <h3>Pronto para jogar?</h3>
                        <p>Entre na fila para encontrar uma partida ranqueada 5v5</p>

                        {currentPlayer && (
                            <S.Requirements>
                                <S.ReqItem>
                                    <S.CheckIcon $met={(currentPlayer.customLp || currentPlayer.currentMMR || 0) >= 0}>{ICONS.CHECK}</S.CheckIcon>
                                    <span>MMR válido</span>
                                </S.ReqItem>
                                <S.ReqItem>
                                    <S.CheckIcon $met={!!queueStatus.isActive}>{ICONS.CHECK}</S.CheckIcon>
                                    <span>Sistema ativo</span>
                                </S.ReqItem>
                                {/* Add Discord check visualization if needed */}
                            </S.Requirements>
                        )}

                        <S.ActionButton
                            $variant="join"
                            disabled={!canJoinQueue}
                            onClick={handleJoinClick}
                        >
                            {ICONS.DISCORD} Entrar na Fila
                        </S.ActionButton>
                    </>
                ) : (
                    <>
                        <h3>Na Fila Discord</h3>
                        <p>Aguardando outros jogadores...</p>
                        <div style={{ fontSize: '1.5rem', fontWeight: 'bold', color: 'var(--primary-blue)', marginBottom: '1rem' }}>
                            {ICONS.CLOCK} {timerDisplay}
                        </div>

                        <S.ActionButton
                            $variant="leave"
                            onClick={handleLeaveClick}
                        >
                            Exit Sair da Fila
                        </S.ActionButton>
                    </>
                )}
            </S.QueueActionArea>

            {/* Modals */}
            <LaneSelector
                isVisible={showLaneSelector}
                currentPreferences={{ primaryLane: '', secondaryLane: '' }}
                currentSummonerName={currentPlayer?.displayName || ''}
                onClose={() => setShowLaneSelector(false)}
                onConfirm={handleConfirmJoin}
            />
        </S.Container>
    );
}
