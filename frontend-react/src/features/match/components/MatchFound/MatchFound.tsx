// MatchFound Component
// Migrated from MatchFound.html

import { useMatchFound } from '../../hooks/useMatchFound';
import * as S from './MatchFound.styles';
import { getProfileIconUrl } from '@/shared/utils/formatters';
import type { UnifiedTeamPlayer } from '@/shared/types';

export function MatchFound() {
    const {
        isVisible,
        matchData,
        timeLeft,
        handleAccept,
        handleDecline,
        getTeamPlayers,
        sortPlayers,
        currentPlayer,
        acceptedCount,
        totalCount,
        progressPercent
    } = useMatchFound();

    if (!isVisible || !matchData) return null;

    const bluePlayers = sortPlayers(getTeamPlayers('blue'));
    const redPlayers = sortPlayers(getTeamPlayers('red'));

    const getLaneIcon = (lane: string) => {
        const icons: Record<string, string> = {
            'top': '⚔️', 'jungle': '🌲', 'mid': '⚡',
            'bot': '🏹', 'adc': '🏹', 'support': '🛡️',
            'fill': '🎲'
        };
        return icons[lane?.toLowerCase()] || '🎲';
    };

    const getAcceptanceIcon = (status: string) => {
        switch (status) {
            case 'accepted': return '✅';
            case 'declined': return '❌';
            case 'timeout': return '⏰';
            default: return '⏳';
        }
    };

    const renderPlayerCard = (player: UnifiedTeamPlayer) => {
        const isCurrent = player.summonerName === currentPlayer?.displayName;
        const isBot = player.summonerName.toLowerCase().startsWith('bot');
        const status = player.acceptanceStatus || 'pending';

        return (
            <S.PlayerCard
                key={player.summonerName}
                $isCurrent={isCurrent}
                $accepted={status === 'accepted'}
                $declined={status === 'declined' || status === 'timeout'}
            >
                <S.AcceptanceStatus $status={status as any}>
                    {getAcceptanceIcon(String(status))}
                </S.AcceptanceStatus>

                <S.PlayerAvatar>
                    <S.ProfileIcon
                        src={isBot ? 'https://ddragon.leagueoflegends.com/cdn/13.24.1/img/profileicon/29.png' : getProfileIconUrl(player.profileIconId || 29)}
                        alt=""
                        onError={(e) => {
                            (e.target as HTMLImageElement).src = getProfileIconUrl(29);
                        }}
                    />
                </S.PlayerAvatar>

                <S.PlayerInfo>
                    <S.PlayerMainInfo>
                        <S.PlayerName>{player.summonerName}</S.PlayerName>
                        <S.LaneBadge $type="primary">
                            {getLaneIcon(player.assignedLane || 'fill')}
                        </S.LaneBadge>
                    </S.PlayerMainInfo>
                    <S.PlayerLanes>
                        <S.AssignedLane>
                            {player.assignedLane?.toUpperCase() || 'FILL'}
                        </S.AssignedLane>
                    </S.PlayerLanes>
                </S.PlayerInfo>
            </S.PlayerCard>
        );
    };

    return (
        <S.Overlay>
            <S.Modal>
                <S.Header>
                    <h2>🎮 Partida Encontrada!</h2>
                </S.Header>

                <S.TeamsContainer>
                    {/* Blue Team */}
                    <S.TeamSection $side="blue">
                        <S.TeamHeader $side="blue">
                            <h3>Time Azul</h3>
                            <S.TeamStart>{matchData.averageMMR?.yourTeam ? Math.round(matchData.averageMMR.yourTeam) : 0} MMR</S.TeamStart>
                        </S.TeamHeader>
                        <S.PlayersList>
                            {bluePlayers.map(renderPlayerCard)}
                        </S.PlayersList>
                    </S.TeamSection>

                    <S.VsDivider>
                        <span>VS</span>
                    </S.VsDivider>

                    {/* Red Team */}
                    <S.TeamSection $side="red">
                        <S.TeamHeader $side="red">
                            <h3>Time Vermelho</h3>
                            <S.TeamStart>{matchData.averageMMR?.enemyTeam ? Math.round(matchData.averageMMR.enemyTeam) : 0} MMR</S.TeamStart>
                        </S.TeamHeader>
                        <S.PlayersList>
                            {redPlayers.map(renderPlayerCard)}
                        </S.PlayersList>
                    </S.TeamSection>
                </S.TeamsContainer>

                <S.AcceptPhase>
                    <S.InfoRow>
                        <S.MatchBalance>
                            <S.BalanceHeader>
                                <h4>⚖️ Balanceamento</h4>
                            </S.BalanceHeader>
                            {/* Simplified balance comparison for now */}
                            <div style={{ display: 'flex', justifyContent: 'space-around', color: '#00f3ff', fontFamily: "'Press Start 2P'", fontSize: '0.7rem', marginTop: '10px' }}>
                                <span>{Math.round(matchData.averageMMR?.yourTeam || 0)}</span>
                                <span>vs</span>
                                <span>{Math.round(matchData.averageMMR?.enemyTeam || 0)}</span>
                            </div>
                        </S.MatchBalance>

                        <S.AcceptanceProgress>
                            <S.ProgressHeader>
                                <S.ProgressText>{acceptedCount}/{totalCount} Aceitaram</S.ProgressText>
                                <S.ProgressText>{Math.round(progressPercent)}%</S.ProgressText>
                            </S.ProgressHeader>
                            <S.ProgressBar>
                                <S.ProgressFill $percent={progressPercent} $complete={acceptedCount === totalCount} />
                            </S.ProgressBar>
                        </S.AcceptanceProgress>
                    </S.InfoRow>

                    <S.CountdownTimer>
                        <S.TimerCircle $urgent={timeLeft <= 10}>
                            {timeLeft}
                        </S.TimerCircle>
                        <S.TimerMessage>
                            <p>{timeLeft}s para aceitar</p>
                        </S.TimerMessage>
                    </S.CountdownTimer>

                    <S.ActionButtons>
                        <S.ActionButton $variant="accept" onClick={handleAccept}>
                            <span>✓</span> Aceitar
                        </S.ActionButton>
                        <S.ActionButton $variant="decline" onClick={handleDecline}>
                            <span>✕</span> Recusar
                        </S.ActionButton>
                    </S.ActionButtons>
                </S.AcceptPhase>

            </S.Modal>
        </S.Overlay>
    );
}

// Helper para imagem interna pois S.ProfileIcon não foi exportado no styles
// Vou adicionar S.ProfileIcon no styles agora pois esqueci no passo anterior
