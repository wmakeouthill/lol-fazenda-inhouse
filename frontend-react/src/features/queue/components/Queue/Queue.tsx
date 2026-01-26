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
        isRefreshing,
        isDataStale,

        // Computed
        canJoinQueue,
        queueHealthColor,
        estimatedTimeText,
        timerDisplay,

        // Actions
        setActiveTab,
        setShowLaneSelector,
        handleJoinClick,
        handleConfirmJoin,
        handleLeaveClick,
        refreshPlayersData,

        // Helpers
        getTimeInQueue,
        hasLinkedNickname,
        getLinkedNickname,
        isUserInQueue,
        isCurrentPlayer,
        inviteToLink,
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
                    <S.RefreshButton onClick={refreshPlayersData} disabled={isRefreshing}>
                        <i className={isRefreshing ? 'fas fa-sync-alt spinning' : 'fas fa-sync-alt'} />
                        <span>Atualizar</span>
                    </S.RefreshButton>
                </S.SectionHeader>

                <S.TableTabs>
                    <S.TabButton $active={activeTab === 'queue'} onClick={() => setActiveTab('queue')}>
                        <i className="fas fa-list" />
                        <span>Na Fila ({queueStatus.playersInQueue})</span>
                    </S.TabButton>
                    <S.TabButton $active={activeTab === 'lobby'} onClick={() => setActiveTab('lobby')}>
                        <i className="fab fa-discord" />
                        <span>Lobby Discord ({discordUsers.length})</span>
                        {isDataStale && (
                            <S.StaleIndicator title="Dados em cache durante reconexão">⚠️</S.StaleIndicator>
                        )}
                    </S.TabButton>
                    <S.TabButton $active={activeTab === 'all'} onClick={() => setActiveTab('all')}>
                        <i className="fas fa-users" />
                        <span>Todos</span>
                    </S.TabButton>
                </S.TableTabs>

                <S.TableContainer>
                    {/* QUEUE TABLE */}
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
                                    <S.TableRow key={player.summonerName || player.id} $isCurrentPlayer={isCurrentPlayer(player)}>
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
                                        <S.ColTime>{getTimeInQueue(player)}</S.ColTime>
                                        <S.ColStatus>
                                            <S.StatusBadge $inQueue>Na Fila</S.StatusBadge>
                                        </S.ColStatus>
                                    </S.TableRow>
                                ))}

                                {(!queueStatus.playersInQueueList || queueStatus.playersInQueueList.length === 0) && (
                                    <S.EmptyState>
                                        <i className="fas fa-users" />
                                        <p>Nenhum jogador na fila</p>
                                    </S.EmptyState>
                                )}
                            </S.TableBody>
                        </>
                    )}

                    {/* DISCORD LOBBY TABLE (Complete) */}
                    {(activeTab === 'lobby' || activeTab === 'all') && (
                        <>
                            <S.TableHeader>
                                <S.ColPlayer>Jogador Discord</S.ColPlayer>
                                <S.ColLol>LoL Account</S.ColLol>
                                <S.ColStatus>Status</S.ColStatus>
                                <S.ColQueue>Na Fila</S.ColQueue>
                                <S.ColActions>Ações</S.ColActions>
                            </S.TableHeader>
                            <S.TableBody>
                                {discordUsers.map((user) => (
                                    <S.TableRow key={user.id} $hasLol={hasLinkedNickname(user)}>
                                        <S.ColPlayer>
                                            <S.DiscordUserInfo>
                                                <i className="fab fa-discord" />
                                                <S.PlayerName>{user.displayName || user.username}</S.PlayerName>
                                            </S.DiscordUserInfo>
                                        </S.ColPlayer>
                                        <S.ColLol>
                                            {hasLinkedNickname(user) ? (
                                                <S.LolAccount>
                                                    <S.LinkedName>{getLinkedNickname(user)}</S.LinkedName>
                                                </S.LolAccount>
                                            ) : (
                                                <S.NoLol>
                                                    <S.NotLinked>Não vinculado</S.NotLinked>
                                                </S.NoLol>
                                            )}
                                        </S.ColLol>
                                        <S.ColStatus>
                                            <S.StatusBadge $online={user.hasAppOpen} $offline={!user.hasAppOpen}>
                                                {user.hasAppOpen ? 'Online' : 'Offline'}
                                            </S.StatusBadge>
                                        </S.ColStatus>
                                        <S.ColQueue>
                                            <S.QueueStatusBadge $inQueue={isUserInQueue(user)} $notInQueue={!isUserInQueue(user)}>
                                                {isUserInQueue(user) ? 'Sim' : 'Não'}
                                            </S.QueueStatusBadge>
                                        </S.ColQueue>
                                        <S.ColActions>
                                            {!hasLinkedNickname(user) && (
                                                <S.DiscordActionButton onClick={() => inviteToLink(user)}>
                                                    <i className="fas fa-link" />
                                                    <span>Vincular</span>
                                                </S.DiscordActionButton>
                                            )}
                                            {hasLinkedNickname(user) && isUserInQueue(user) && (
                                                <S.QueueStatusBadge $inQueue>✅ Na Fila</S.QueueStatusBadge>
                                            )}
                                            {hasLinkedNickname(user) && !isUserInQueue(user) && (
                                                <S.QueueStatusBadge $notInQueue>Aguardando</S.QueueStatusBadge>
                                            )}
                                        </S.ColActions>
                                    </S.TableRow>
                                ))}
                                {discordUsers.length === 0 && (
                                    <S.EmptyState>
                                        <i className="fab fa-discord" />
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
                    <S.JoinQueueSection>
                        <S.QueueInfo>
                            <h3>Pronto para jogar?</h3>
                            <p>Entre na fila para encontrar uma partida ranqueada 5v5</p>

                            {currentPlayer && (
                                <S.Requirements>
                                    <S.ReqItem>
                                        <S.CheckIcon $met={(currentPlayer.customLp || currentPlayer.currentMMR || 0) >= 0}>
                                            <i className="icon-check" />
                                        </S.CheckIcon>
                                        <span>MMR válido</span>
                                    </S.ReqItem>
                                    <S.ReqItem>
                                        <S.CheckIcon $met={!!queueStatus.isActive}>
                                            <i className="icon-check" />
                                        </S.CheckIcon>
                                        <span>Sistema ativo</span>
                                    </S.ReqItem>
                                </S.Requirements>
                            )}
                        </S.QueueInfo>

                        <S.ButtonWrapper>
                            <S.QueueButton
                                $variant="join"
                                disabled={!canJoinQueue}
                                onClick={handleJoinClick}
                            >
                                <i className="fab fa-discord" />
                                <span>Entrar na Fila Discord</span>
                            </S.QueueButton>
                        </S.ButtonWrapper>

                        {/* Discord Status Info */}
                        <S.DiscordStatusInfo>
                            <S.StatusRow>
                                <S.StatusItem $connected={isDiscordConnected}>
                                    <S.StatusIndicatorDot />
                                    <span>Discord: {isDiscordConnected ? 'Conectado' : 'Desconectado'}</span>
                                </S.StatusItem>
                                <S.StatusItem $connected={discordUsers.length > 0}>
                                    <S.StatusIndicatorDot />
                                    <span>Usuários Online: {discordUsers.length}</span>
                                </S.StatusItem>
                            </S.StatusRow>
                        </S.DiscordStatusInfo>

                        {/* LCU Info Section */}
                        {currentPlayer?.displayName && (
                            <S.LcuInfoSection>
                                <S.LcuInfo>
                                    <h4>🎮 Dados do LoL Detectados</h4>
                                    <S.LcuDetails>
                                        <S.LolInfo>
                                            <span className="label">LoL:</span>
                                            <span className="value">{currentPlayer.displayName}</span>
                                        </S.LolInfo>
                                        <S.DiscordInfo>
                                            <span className="label">Discord:</span>
                                            <span className="value">{isDiscordConnected ? 'Conectado' : 'Desconectado'}</span>
                                        </S.DiscordInfo>
                                        <S.StatusInfo>
                                            <i className="fas fa-check-circle" />
                                            <span>Backend identifica automaticamente sua vinculação Discord</span>
                                        </S.StatusInfo>
                                    </S.LcuDetails>
                                </S.LcuInfo>
                            </S.LcuInfoSection>
                        )}

                        {/* LCU Warning */}
                        {!currentPlayer?.displayName && (
                            <S.LcuWarning>
                                <S.WarningInfo>
                                    <h4>⚠️ Dados do LoL Não Detectados</h4>
                                    <p>
                                        Certifique-se de que o League of Legends está aberto para ser
                                        identificado automaticamente na fila
                                    </p>
                                </S.WarningInfo>
                            </S.LcuWarning>
                        )}
                    </S.JoinQueueSection>
                ) : (
                    <S.InQueueSection>
                        <S.QueueStatusInfo>
                            <h3>Na Fila Discord</h3>
                            <p>Aguardando outros jogadores...</p>
                            <S.QueueTimer>
                                <i className="icon-clock" />
                                <span>{timerDisplay}</span>
                            </S.QueueTimer>
                        </S.QueueStatusInfo>

                        <S.ButtonWrapper>
                            <S.QueueButton
                                $variant="leave"
                                onClick={handleLeaveClick}
                            >
                                <i className="icon-exit" />
                                <span>Sair da Fila</span>
                            </S.QueueButton>
                        </S.ButtonWrapper>
                    </S.InQueueSection>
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
