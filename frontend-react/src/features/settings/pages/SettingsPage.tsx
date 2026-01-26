import { useState } from 'react';
import { useSettings } from '../hooks/useSettings';
import * as S from './SettingsPage.styles';
import { getProfileIconUrl } from '@/shared/utils/formatters';
import { AdjustLpModal } from '../components/AdjustLpModal';
import { ChampionshipModal } from '../components/ChampionshipModal';

export function SettingsPage() {
    const {
        currentPlayer,
        isConnected,
        lcuStatus,
        isDiscordConnected,
        form: { values: form, handleChange },
        isSpecialUser,
        refreshLCUConnection,
        savePlayerSettings,
        refreshPlayerData,
        clearPlayerData,
        updateRiotApiKey,
        updateDiscordBotToken,
        updateDiscordChannel,
        testDraftTimerMessages
    } = useSettings();

    // Modal states
    const [showAdjustLp, setShowAdjustLp] = useState(false);
    const [showChampionship, setShowChampionship] = useState(false);

    return (
        <S.Container>
            <S.Header>
                ⚙️ Configurações
            </S.Header>

            <S.SettingsGrid>
                {/* 1. Auto Detection Card */}
                <S.Card>
                    <S.CardHeader>
                        <span>🤖</span>
                        <h3>Detecção Automática</h3>
                    </S.CardHeader>
                    <S.CardDescription>
                        O aplicativo pode detectar automaticamente suas informações do League of Legends
                    </S.CardDescription>

                    <S.ActionButton
                        onClick={refreshLCUConnection}
                        disabled={!isConnected}
                    >
                        🔄 Detectar do LoL Cliente
                    </S.ActionButton>

                    {/* Test Draft Timer Button - Note: inDraftPhase would come from match store if needed */}
                    <S.ActionButton
                        $variant="secondary"
                        onClick={testDraftTimerMessages}
                        style={{ marginTop: '1rem' }}
                    >
                        🧪 Testar Timer do Draft
                    </S.ActionButton>

                    {lcuStatus?.isConnected && (
                        <S.StatusBox>
                            <p>✅ Cliente do LoL conectado</p>
                            {currentPlayer && (
                                <p style={{ color: 'var(--text-secondary)', margin: 0 }}>
                                    Jogador detectado: <strong style={{ color: 'var(--primary-gold)' }}>{currentPlayer.summonerName}</strong>
                                </p>
                            )}
                        </S.StatusBox>
                    )}
                </S.Card>

                {/* 2. Manual Configuration Card - Show if NO player detected */}
                {!currentPlayer && (
                    <S.Card>
                        <S.CardHeader>
                            <span>📝</span>
                            <h3>Configuração Manual</h3>
                        </S.CardHeader>
                        <S.CardDescription>
                            Se a detecção automática não funcionar, configure manualmente
                        </S.CardDescription>

                        <form onSubmit={(e) => { e.preventDefault(); savePlayerSettings(); }}>
                            <S.FormGroup>
                                <S.Label htmlFor="summonerName">Nome do Invocador:</S.Label>
                                <S.Input
                                    id="summonerName"
                                    value={form.summonerName}
                                    onChange={(e) => handleChange('summonerName', e.target.value)}
                                    placeholder="Seu nome no LoL"
                                />
                            </S.FormGroup>

                            <S.FormGroup>
                                <S.Label htmlFor="region">Região:</S.Label>
                                <S.Select
                                    id="region"
                                    value={form.region}
                                    onChange={(e) => handleChange('region', e.target.value)}
                                >
                                    <option value="br1">Brasil</option>
                                    <option value="na1">América do Norte</option>
                                    <option value="euw1">Europa Oeste</option>
                                    <option value="eun1">Europa Nordeste</option>
                                </S.Select>
                            </S.FormGroup>

                            <S.ActionButton type="submit">
                                💾 Salvar Configurações
                            </S.ActionButton>
                        </form>
                    </S.Card>
                )}

                {/* 3. Current Configuration Card */}
                {currentPlayer && (
                    <S.Card>
                        <S.CardHeader>
                            <span>👤</span>
                            <h3>Configuração Atual</h3>
                        </S.CardHeader>

                        <S.PlayerProfileCard>
                            <S.ProfileImage
                                src={getProfileIconUrl(currentPlayer.profileIconId || 29)}
                                onError={(e) => (e.currentTarget.src = getProfileIconUrl(29))}
                                alt="Profile"
                            />
                            <S.PlayerInfo>
                                <h4>{currentPlayer.displayName || currentPlayer.summonerName}</h4>
                                <p>Nível {currentPlayer.summonerLevel || 'N/A'} • Região: {currentPlayer.region}</p>
                                <p className="mmr">MMR: {currentPlayer.currentMMR}</p>
                                {currentPlayer.rank && (
                                    <p>Ranqueada: {currentPlayer.rank.tier} {currentPlayer.rank.rank} ({currentPlayer.rank.lp} LP)</p>
                                )}
                            </S.PlayerInfo>
                        </S.PlayerProfileCard>

                        <S.ButtonGroup>
                            <S.ActionButton onClick={refreshPlayerData}>
                                🔄 Atualizar Dados
                            </S.ActionButton>
                            <S.ActionButton $variant="danger" onClick={clearPlayerData}>
                                🗑️ Limpar Dados
                            </S.ActionButton>
                        </S.ButtonGroup>
                    </S.Card>
                )}

                {/* 4. Riot API & Admin (Special Users Only) */}
                {isSpecialUser && (
                    <>
                        <S.Card>
                            <S.CardHeader>
                                <span>🛠️</span>
                                <h3>Admin Tools</h3>
                            </S.CardHeader>
                            <S.CardDescription>
                                Ferramentas administrativas para usuários especiais.
                            </S.CardDescription>

                            <S.ButtonGroup>
                                <S.ActionButton
                                    $variant="secondary"
                                    onClick={() => setShowAdjustLp(true)}
                                >
                                    💰 Ajustar LP (Manual)
                                </S.ActionButton>
                                <S.ActionButton
                                    $variant="secondary"
                                    onClick={() => setShowChampionship(true)}
                                >
                                    🏆 Gerenciar Campeonatos
                                </S.ActionButton>
                            </S.ButtonGroup>
                        </S.Card>

                        <S.Card>
                            <S.CardHeader>
                                <span>🔑</span>
                                <h3>Configuração da Riot API</h3>
                            </S.CardHeader>
                            <S.CardDescription>
                                Para acessar dados completos do Riot Games, configure sua API key
                            </S.CardDescription>

                            <S.FormGroup>
                                <S.Label htmlFor="riotApiKey">Riot API Key:</S.Label>
                                <S.Input
                                    type="password"
                                    id="riotApiKey"
                                    value={form.riotApiKey}
                                    onChange={(e) => handleChange('riotApiKey', e.target.value)}
                                    placeholder="RGAPI-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                                />
                                <S.SmallText>
                                    Obtenha sua API key em:{' '}
                                    <a href="https://developer.riotgames.com" target="_blank" rel="noopener noreferrer">
                                        developer.riotgames.com
                                    </a>
                                </S.SmallText>
                            </S.FormGroup>

                            <S.ActionButton onClick={updateRiotApiKey}>
                                🔑 Configurar API Key
                            </S.ActionButton>
                        </S.Card>

                        <S.Card>
                            <S.CardHeader>
                                <span>🤖</span>
                                <h3>Discord Bot</h3>
                            </S.CardHeader>
                            <S.CardDescription>
                                Configure o bot do Discord para automação de filas e matchmaking
                            </S.CardDescription>

                            <S.FormGroup>
                                <S.Label htmlFor="discordBotToken">Discord Bot Token:</S.Label>
                                <S.Input
                                    type="password"
                                    id="discordBotToken"
                                    value={form.discordBotToken}
                                    onChange={(e) => handleChange('discordBotToken', e.target.value)}
                                    placeholder="MTxxxxxxxxxxxxxxxxxxxxxxxxxx.xxxxxx.xxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                                />
                                <S.SmallText>
                                    Crie um bot Discord em:{' '}
                                    <a href="https://discord.com/developers/applications" target="_blank" rel="noopener noreferrer">
                                        discord.com/developers/applications
                                    </a>
                                </S.SmallText>
                            </S.FormGroup>

                            <S.FormGroup>
                                <S.Label htmlFor="discordChannel">Canal do Discord:</S.Label>
                                <S.Input
                                    id="discordChannel"
                                    value={form.discordChannel}
                                    onChange={(e) => handleChange('discordChannel', e.target.value)}
                                    placeholder="lol-matchmaking"
                                />
                                <S.SmallText>
                                    Nome do canal de voz que será monitorado para matchmaking
                                </S.SmallText>
                            </S.FormGroup>

                            <S.ActionButton $variant="discord" onClick={updateDiscordBotToken} style={{ marginBottom: '0.5rem' }}>
                                🤖 Configurar Discord Bot
                            </S.ActionButton>

                            <S.ActionButton $variant="discord" onClick={updateDiscordChannel}>
                                🎯 Configurar Canal
                            </S.ActionButton>

                            {isDiscordConnected && (
                                <div style={{ marginTop: '1rem', padding: '1rem', background: 'rgba(88, 101, 242, 0.1)', border: '1px solid rgba(88, 101, 242, 0.3)', borderRadius: '8px' }}>
                                    <p style={{ color: '#5865f2', margin: 0, fontWeight: 'bold' }}>✅ Discord Bot conectado</p>
                                </div>
                            )}
                        </S.Card>
                    </>
                )}
            </S.SettingsGrid>

            {/* Modals */}
            <AdjustLpModal
                isOpen={showAdjustLp}
                onClose={() => setShowAdjustLp(false)}
            />
            <ChampionshipModal
                isOpen={showChampionship}
                onClose={() => setShowChampionship(false)}
            />
        </S.Container>
    );
}
