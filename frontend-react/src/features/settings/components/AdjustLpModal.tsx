import { useState, useEffect } from 'react';
import { api } from '@/shared/services/api';
import * as S from './SettingsModal.styles';

interface Props {
    isOpen: boolean;
    onClose: () => void;
    onSuccess?: () => void;
}

export function AdjustLpModal({ isOpen, onClose, onSuccess }: Props) {
    const [players, setPlayers] = useState<any[]>([]);
    const [selectedPlayer, setSelectedPlayer] = useState('');
    const [lpAdjustment, setLpAdjustment] = useState<number>(0);
    const [reason, setReason] = useState('');
    const [loading, setLoading] = useState(false);
    const [message, setMessage] = useState<{ type: 'success' | 'error', text: string } | null>(null);

    // Reset when modal opens
    useEffect(() => {
        if (isOpen) {
            loadPlayers();
            resetForm();
        }
    }, [isOpen]);

    const resetForm = () => {
        setSelectedPlayer('');
        setLpAdjustment(0);
        setReason('');
        setMessage(null);
    };

    const loadPlayers = async () => {
        try {
            setLoading(true);
            const response = await api.get('/player/all');
            if (response.data?.success && response.data?.players) {
                const sorted = response.data.players.sort((a: any, b: any) =>
                    a.summonerName.localeCompare(b.summonerName)
                );
                setPlayers(sorted);
            }
        } catch (error) {
            setMessage({ type: 'error', text: 'Erro ao carregar lista de jogadores' });
        } finally {
            setLoading(false);
        }
    };

    const handleAdjust = async () => {
        if (!selectedPlayer || lpAdjustment === 0) return;

        try {
            setLoading(true);
            setMessage(null);

            const response = await api.post('/admin/adjust-player-lp', {
                summonerName: selectedPlayer,
                lpAdjustment: Number(lpAdjustment),
                reason
            });

            if (response.data?.success) {
                const change = lpAdjustment > 0 ? `+${lpAdjustment}` : lpAdjustment;
                setMessage({
                    type: 'success',
                    text: `LP ajustado! ${response.data.previousLp} → ${response.data.newLp} (${change})`
                });

                if (onSuccess) onSuccess();

                // Auto close logic or reset after delay?
                // Angular resets form after 2s.
                setTimeout(() => resetForm(), 2000);
            } else {
                setMessage({ type: 'error', text: response.data?.message || 'Erro ao ajustar LP' });
            }
        } catch (error: any) {
            const msg = error.response?.data?.message || error.message || 'Erro ao ajustar LP do jogador';
            setMessage({ type: 'error', text: msg });
        } finally {
            setLoading(false);
        }
    };

    if (!isOpen) return null;

    return (
        <S.ModalOverlay onClick={onClose}>
            <S.ModalContainer onClick={e => e.stopPropagation()}>
                <S.ModalHeader>
                    <h2>💰 Ajustar Pontos (LP)</h2>
                    <S.CloseButton onClick={onClose}>✕</S.CloseButton>
                </S.ModalHeader>

                <S.ModalBody>
                    <S.FormGroup>
                        <S.Label>Jogador:</S.Label>
                        <S.Select
                            value={selectedPlayer}
                            onChange={e => setSelectedPlayer(e.target.value)}
                            disabled={loading}
                        >
                            <option value="">Selecione um jogador</option>
                            {players.map(p => (
                                <option key={p.id || p.summonerName} value={p.summonerName}>
                                    {p.summonerName} (LP: {p.customLp || 0})
                                </option>
                            ))}
                        </S.Select>
                    </S.FormGroup>

                    <S.FormGroup>
                        <S.Label>Ajuste de LP:</S.Label>
                        <S.Input
                            type="number"
                            placeholder="Ex: +50 ou -30"
                            value={lpAdjustment}
                            onChange={e => setLpAdjustment(Number(e.target.value))}
                            disabled={loading}
                        />
                        <S.HelpText>Use valores positivos para adicionar e negativos para remover</S.HelpText>
                    </S.FormGroup>

                    <S.FormGroup>
                        <S.Label>Motivo (opcional):</S.Label>
                        <S.Input
                            type="text"
                            placeholder="Ex: Correção manual, evento especial..."
                            value={reason}
                            onChange={e => setReason(e.target.value)}
                            disabled={loading}
                        />
                    </S.FormGroup>

                    {message && (
                        <S.Alert $type={message.type}>
                            {message.type === 'success' ? '✅' : '❌'} {message.text}
                        </S.Alert>
                    )}

                    {loading && (
                        <div style={{ textAlign: 'center', color: 'var(--primary-gold)' }}>
                            Processando...
                        </div>
                    )}
                </S.ModalBody>

                <S.ModalFooter>
                    <S.Button $variant="secondary" onClick={onClose} disabled={loading}>
                        Cancelar
                    </S.Button>
                    <S.Button
                        $variant="primary"
                        onClick={handleAdjust}
                        disabled={loading || !selectedPlayer || lpAdjustment === 0}
                    >
                        Ajustar LP
                    </S.Button>
                </S.ModalFooter>
            </S.ModalContainer>
        </S.ModalOverlay>
    );
}
