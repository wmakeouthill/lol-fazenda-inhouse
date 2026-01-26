// Lane Selector Component
// Migrated from lane-selector.html

import { useLaneSelector } from '../../hooks/useLaneSelector';
import type { LaneSelectorProps } from '../../types/queue.types';
import * as S from './LaneSelector.styles';

export function LaneSelector({
    isVisible,
    currentPreferences,
    currentSummonerName,
    onClose,
    onConfirm
}: LaneSelectorProps) {
    const {
        lanes,
        selectedPrimary,
        selectedSecondary,
        isPlayerOnDiscord,
        selectPrimaryLane,
        selectSecondaryLane,
        isValidSelection,
        getLaneName,
        getLaneIcon
    } = useLaneSelector(isVisible, currentPreferences, currentSummonerName);

    if (!isVisible) return null;

    return (
        <S.Overlay $visible={isVisible} onClick={onClose}>
            <S.Modal onClick={(e) => e.stopPropagation()}>
                <S.Header>
                    <h3>⚡ SELECIONAR POSIÇÕES</h3>
                    <S.CloseButton onClick={onClose}>✕</S.CloseButton>
                </S.Header>

                <S.Content>
                    {/* Primary Lane Selection */}
                    <S.SelectionSection>
                        <h4>▸ LANE PRIMÁRIA</h4>
                        <S.LaneGrid>
                            {lanes.map((lane) => (
                                <S.LaneButton
                                    key={`primary-${lane.id}`}
                                    $selected={selectedPrimary === lane.id}
                                    onClick={() => selectPrimaryLane(lane.id)}
                                >
                                    <S.LaneIcon>{lane.icon}</S.LaneIcon>
                                    <S.LaneName>{lane.name}</S.LaneName>
                                    <S.LaneDesc>{lane.description}</S.LaneDesc>
                                </S.LaneButton>
                            ))}
                        </S.LaneGrid>
                    </S.SelectionSection>

                    {/* Secondary Lane Selection */}
                    {selectedPrimary && (
                        <S.SelectionSection>
                            <h4>▸ LANE SECUNDÁRIA</h4>
                            <S.LaneGrid>
                                {lanes.map((lane) => (
                                    <S.LaneButton
                                        key={`secondary-${lane.id}`}
                                        $selected={selectedSecondary === lane.id}
                                        $disabled={lane.id === selectedPrimary}
                                        disabled={lane.id === selectedPrimary}
                                        onClick={() => selectSecondaryLane(lane.id)}
                                    >
                                        <S.LaneIcon>{lane.icon}</S.LaneIcon>
                                        <S.LaneName>{lane.name}</S.LaneName>
                                        <S.LaneDesc>{lane.description}</S.LaneDesc>
                                    </S.LaneButton>
                                ))}
                            </S.LaneGrid>
                        </S.SelectionSection>
                    )}

                    {/* Summary */}
                    {selectedPrimary && selectedSecondary && (
                        <S.SelectionSummary>
                            <h4>✓ RESUMO</h4>
                            <S.SummaryItem>
                                <strong>PRIMÁRIA:</strong> {getLaneIcon(selectedPrimary)} {getLaneName(selectedPrimary)}
                            </S.SummaryItem>
                            <S.SummaryItem>
                                <strong>SECUNDÁRIA:</strong> {getLaneIcon(selectedSecondary)} {getLaneName(selectedSecondary)}
                            </S.SummaryItem>
                        </S.SelectionSummary>
                    )}

                    {/* Warnings */}
                    {!isPlayerOnDiscord && selectedPrimary && selectedSecondary && (
                        <S.WarningMessage>
                            <span className="warning-icon">⚠️</span>
                            <span className="warning-text">DISCORD OFFLINE - Conecte-se ao Discord monitorado para entrar na fila</span>
                        </S.WarningMessage>
                    )}
                </S.Content>

                <S.Footer>
                    <S.Button $variant="secondary" onClick={onClose}>
                        ✕ CANCELAR
                    </S.Button>
                    <S.Button
                        $variant="primary"
                        disabled={!isValidSelection()}
                        title={!isPlayerOnDiscord ? 'Você precisa estar no Discord monitorado' : ''}
                        onClick={() => onConfirm({ primaryLane: selectedPrimary, secondaryLane: selectedSecondary })}
                    >
                        ▶ ENTRAR NA FILA
                    </S.Button>
                </S.Footer>
            </S.Modal>
        </S.Overlay>
    );
}
