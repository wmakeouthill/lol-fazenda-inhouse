import { useState, useEffect } from 'react';
import { api } from '@/shared/services/api';
import * as S from './SettingsModal.styles';

interface Props {
    isOpen: boolean;
    onClose: () => void;
    onSuccess?: () => void;
}

export function ChampionshipModal({ isOpen, onClose, onSuccess }: Props) {
    const [players, setPlayers] = useState<any[]>([]);
    const [championships, setChampionships] = useState<any[]>([]);
    const [selectedPlayer, setSelectedPlayer] = useState('');
    const [selectedChamp, setSelectedChamp] = useState<any>(null);
    const [customLpBonus, setCustomLpBonus] = useState<number>(0);
    const [loading, setLoading] = useState(false);
    const [message, setMessage] = useState<{ type: 'success' | 'error', text: string } | null>(null);

    useEffect(() => {
        if (isOpen) {
            loadInitialData();
            resetForm();
        }
    }, [isOpen]);

    const resetForm = () => {
        setSelectedPlayer('');
        setSelectedChamp(null);
        setCustomLpBonus(0);
        setMessage(null);
    };

    const loadInitialData = async () => {
        setLoading(true);
        try {
            const [playersRes, titlesRes] = await Promise.all([
                api.get('/player/all'),
                api.get('/admin/championship-titles')
            ]);

            if (playersRes.data?.success) {
                setPlayers(playersRes.data.players.sort((a: any, b: any) =>
                    a.summonerName.localeCompare(b.summonerName)
                ));
            }
            if (titlesRes.data?.titles) {
                setChampionships(titlesRes.data.titles);
            }
        } catch (error) {
            setMessage({ type: 'error', text: 'Erro ao carregar dados iniciais' });
        } finally {
            setLoading(false);
        }
    };

    const handleChampSelect = (champ: any) => {
        setSelectedChamp(champ);
        setCustomLpBonus(champ.defaultLp);
    };

    const handleAward = async () => {
        if (!selectedPlayer || !selectedChamp) return;

        try {
            setLoading(true);
            setMessage(null);

            const response = await api.post('/admin/award-championship', {
                summonerName: selectedPlayer,
                championshipTitle: selectedChamp.name,
                lpBonus: Number(customLpBonus)
            });

            if (response.data?.success) {
                setMessage({
                    type: 'success',
                    text: `🏆 Título concedido! ${selectedChamp.name} (+${customLpBonus} LP)`
                });

                if (onSuccess) onSuccess();
                setTimeout(() => resetForm(), 3000);
            } else {
                setMessage({ type: 'error', text: response.data?.message || 'Erro ao premiar jogador' });
            }
        } catch (error: any) {
            const msg = error.response?.data?.message || 'Erro ao premiar jogador. Verifique permissões.';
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
                    <h2>🏆 Premiar Campeonato</h2>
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
                                    {p.summonerName}
                                </option>
                            ))}
                        </S.Select>
                    </S.FormGroup>

                    <S.FormGroup>
                        <S.Label>Título de Campeonato:</S.Label>
                        <S.CustomListGrid>
                            {championships.map(champ => (
                                <S.ListItem
                                    key={champ.id}
                                    $selected={selectedChamp?.id === champ.id}
                                    onClick={() => handleChampSelect(champ)}
                                >
                                    <div className="title">{champ.name}</div>
                                    <div className="desc">{champ.description}</div>
                                    <div className="bonus">+{champ.defaultLp} LP</div>
                                </S.ListItem>
                            ))}
                        </S.CustomListGrid>
                    </S.FormGroup>

                    {selectedChamp && (
                        <S.FormGroup>
                            <S.Label>Bônus de LP:</S.Label>
                            <S.Input
                                type="number"
                                min="1"
                                value={customLpBonus}
                                onChange={e => setCustomLpBonus(Number(e.target.value))}
                                disabled={loading}
                            />
                            <S.HelpText>Você pode ajustar o bônus de LP padrão</S.HelpText>
                        </S.FormGroup>
                    )}

                    {selectedPlayer && selectedChamp && (
                        <S.PreviewBox>
                            <S.PreviewHeader>📋 Preview da Premiação:</S.PreviewHeader>
                            <S.PreviewItem>
                                <span>Jogador:</span>
                                <span>{selectedPlayer}</span>
                            </S.PreviewItem>
                            <S.PreviewItem>
                                <span>Título:</span>
                                <span>{selectedChamp.name}</span>
                            </S.PreviewItem>
                            <S.PreviewItem>
                                <span>Bônus LP:</span>
                                <span>+{customLpBonus}</span>
                            </S.PreviewItem>
                        </S.PreviewBox>
                    )}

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
                        onClick={handleAward}
                        disabled={loading || !selectedPlayer || !selectedChamp}
                    >
                        🏆 Premiar Jogador
                    </S.Button>
                </S.ModalFooter>
            </S.ModalContainer>
        </S.ModalOverlay>
    );
}
