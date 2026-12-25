import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { LaneSelectorComponent } from './components/lane-selector/lane-selector';
import { QueueComponent } from './components/queue/queue';
import { ApiService } from './services/api';
import { BotService } from './services/bot.service';
import { DiscordIntegrationService } from './services/discord-integration.service';
import { ElectronGameActionsService } from './services/electron-game-actions.service';

// A fila na tela (E140, E142, E143, E145, E156, E157)
describe('Fila na tela', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
  const fila = (espera = 90) => ({
    playersInQueue: 1, isActive: true, averageWaitTime: 994,
    playersInQueueList: [{ summonerName: 'Ana#BR1', isCurrentPlayer: true, primaryLane: 'top', secondaryLane: 'mid',
      customMmr: 1500, joinTime: new Date(Date.now() - espera * 1000).toISOString() }],
  });
  const texto = (fixture: any, seletor: string) =>
    (fixture.nativeElement.querySelector(seletor)?.textContent ?? '').replace(/\s+/g, ' ').trim();

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  const cartao = (inQueue: boolean) => {
    const fixture = TestBed.createComponent(QueueComponent);
    fixture.componentRef.setInput('currentPlayer', eu);
    fixture.componentRef.setInput('isInQueue', inQueue);
    return fixture;
  };

  it('E140: depois do aceite vencido, o cartão volta a contar o tempo preservado', () => {
    const fixture = cartao(true);
    fixture.componentRef.setInput('queueStatus', fila());
    fixture.detectChanges();
    // formou a partida: a lista chega sem mim, ainda "na fila"; venceu o aceite: volto à lista
    fixture.componentRef.setInput('queueStatus', { ...fila(), playersInQueueList: [], playersInQueue: 0 });
    fixture.detectChanges();
    fixture.componentRef.setInput('queueStatus', fila(120));
    fixture.detectChanges();

    expect(texto(fixture, '.queue-time')).toBe('02:00 na fila');
    fixture.destroy();
  });

  it('E142: enquanto o servidor não respondeu quem sou, o botão espera sem dizer que estou fora', () => {
    const fixture = cartao(false);
    fixture.componentRef.setInput('checkingQueue', true);
    fixture.componentRef.setInput('queueStatus', fila());
    (fixture.componentInstance as any).isDiscordConnected.set(true);
    fixture.detectChanges();

    const botao = fixture.nativeElement.querySelector('.join-btn') as HTMLButtonElement;
    expect(botao.disabled).toBeTrue();
    expect(texto(fixture, '.join-btn')).toBe('Verificando a fila...');
    expect(fixture.nativeElement.textContent).not.toContain('Pronto para jogar?');
    fixture.destroy();
  });

  it('E142: a resposta do servidor diz se estou na fila', () => {
    (window as any).electronAPI = { isElectron: () => false, getSessionContext: () => ({ customSessionId: 's' }) };
    const api = TestBed.inject(ApiService) as any;
    spyOn(api, 'isElectron').and.returnValue(true);
    let status: any;
    api.getQueueStatus('Ana#BR1').subscribe((s: any) => (status = s));
    TestBed.inject(HttpTestingController).expectOne((p) => p.url.includes('/queue/status'))
      .flush({ playersInQueue: 1, isCurrentPlayerInQueue: true });
    expect(status.isCurrentPlayerInQueue).toBeTrue();

    // sem sessão o servidor não sabe quem é: não é uma resposta
    (window as any).electronAPI.getSessionContext = () => ({});
    api.getQueueStatus('Ana#BR1').subscribe((s: any) => (status = s));
    TestBed.inject(HttpTestingController).expectOne((p) => p.url.includes('/queue/status'))
      .flush({ playersInQueue: 1, isCurrentPlayerInQueue: false });
    expect(status.isCurrentPlayerInQueue).toBeUndefined();
    delete (window as any).electronAPI;
  });

  it('E143: nome com acento decomposto é a mesma pessoa no seletor de rota e no draft', () => {
    const composto = 'Jo\u00e3o#BR1';
    const decomposto = 'Joa\u0303o#BR1';
    spyOn(TestBed.inject(DiscordIntegrationService), 'getDiscordUsersOnline')
      .and.returnValue([{ linkedNickname: composto }]);
    const seletor = TestBed.createComponent(LaneSelectorComponent).componentInstance;
    seletor.currentSummonerName = decomposto;
    seletor.checkPlayerOnDiscord();
    expect(seletor.isPlayerOnDiscord).toBeTrue();

    const bots = TestBed.inject(BotService);
    expect(bots.comparePlayers({ summonerName: decomposto }, { summonerName: composto })).toBeTrue();
    expect(bots.comparePlayers({ summonerName: 'Ana#BR1' }, { summonerName: 'Ana#EUW' })).toBeFalse();
  });

  it('E145: clique duplo em Sair da Fila manda um pedido e dá um aviso', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.isElectron = true;
    app.currentPlayer = eu;
    const sair = spyOn(TestBed.inject(ElectronGameActionsService), 'leaveQueue')
      .and.callFake(() => new Promise((ok) => setTimeout(() => ok({ success: true } as any), 20)));
    const aviso = spyOn(app, 'addNotification');
    spyOn(app, 'refreshQueueStatus');

    await Promise.all([app.leaveQueue(), app.leaveQueue()]);

    expect(sair).toHaveBeenCalledTimes(1);
    expect(aviso).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('E156: o aviso do seletor de rota diz o que há, legível', () => {
    spyOn(TestBed.inject(DiscordIntegrationService), 'getDiscordUsersOnline').and.returnValue([]);
    const fixture = TestBed.createComponent(LaneSelectorComponent);
    const tela = fixture.componentInstance as any;
    tela.isVisible = true;
    tela.currentSummonerName = 'Ana#BR1';
    tela.currentPreferences = { primaryLane: 'top', secondaryLane: 'mid' };
    fixture.componentRef.setInput('discordConnected', true);
    fixture.detectChanges();
    const aviso = fixture.nativeElement.querySelector('.warning-text') as HTMLElement;
    expect(aviso.textContent).toContain('não está no canal monitorado');
    expect(aviso.textContent).not.toContain('OFFLINE');
    expect(parseFloat(getComputedStyle(aviso).fontSize)).toBeGreaterThanOrEqual(12);

    fixture.componentRef.setInput('discordConnected', false);
    fixture.detectChanges();
    expect(aviso.textContent).toContain('Discord desconectado');
    fixture.destroy();
  });

  it('E157: a tabela mostra posição e MMR, e a média de espera em minutos', () => {
    const fixture = cartao(true);
    fixture.componentRef.setInput('queueStatus', fila());
    fixture.detectChanges();

    const linha = fixture.nativeElement.querySelector('.table-row') as HTMLElement;
    expect(texto(fixture, '.table-row .col-position')).toBe('1');
    expect(texto(fixture, '.table-row .col-mmr')).toBe('1500');
    expect(fixture.nativeElement.textContent).toContain('16m 34s');
    expect(linha).toBeTruthy();
    // nenhum ícone sem desenho
    expect(fixture.nativeElement.querySelectorAll('.stat-icon i:empty').length).toBe(0);
    fixture.destroy();
  });
});
