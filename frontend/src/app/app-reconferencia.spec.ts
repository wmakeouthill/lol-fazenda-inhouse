import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { of } from 'rxjs';
import { App } from './app';
import { QueueComponent } from './components/queue/queue';
import { GameInProgressComponent } from './components/game-in-progress/game-in-progress';
import { ConfirmService } from './components/confirm-dialog/confirm-dialog';
import { MatchFoundComponent } from './components/match-found/match-found';
import { ElectronGameActionsService } from './services/electron-game-actions.service';

const ana = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
const recusada = { situacao: 'recusada', summonerName: null, customSessionId: null, recusada: 'Ana#BR1' };
const motivo = 'Esta conta já está aberta em outro computador.';
const assenta = () => new Promise((resolver) => setTimeout(resolver));

describe('Reconferência da fase 18 na tela', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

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
    delete (window as any).electronAPI;
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove());
  });

  const caixa = () => document.querySelector('.confirm-dialog');
  const botao = (texto: string) =>
    [...document.querySelectorAll<HTMLButtonElement>('.confirm-dialog button')]
      .find((b) => b.textContent!.includes(texto));

  function cancelamentos() {
    const pedidos: number[] = [];
    const acoes = TestBed.inject(ElectronGameActionsService);
    spyOn(acoes, 'isElectron').and.returnValue(true);
    spyOn(acoes, 'cancelMatch').and.callFake(async (dados: any) => {
      pedidos.push(dados.matchId);
      return { success: true } as any;
    });
    return pedidos;
  }

  it('a pergunta de cancelar fecha quando a partida acaba e não vale para a seguinte (E262)', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const cancelou = cancelamentos();
    app.currentPlayer = ana;
    app.draftData = { matchId: 7 };
    app.inDraftPhase = true;
    const saida = app.exitDraft();
    await assenta();

    app.handleCancelled({ matchId: 7 });
    app.matchFoundData = { matchId: 8 };
    fixture.detectChanges();
    await assenta();

    expect(caixa()).toBeNull();
    await saida;
    expect(cancelou).toEqual([]);
    expect(app.matchFoundData).toEqual({ matchId: 8 });
  });

  it('a resposta dada depois de a partida mudar não vale, mesmo sem a tela redesenhar (E262)', async () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    const cancelou = cancelamentos();
    app.draftData = { matchId: 7 };
    app.inDraftPhase = true;
    const saida = app.exitDraft();
    await assenta();

    app.draftData = { matchId: 8 };
    botao('Cancelar')!.click();
    await saida;

    expect(cancelou).toEqual([]);
  });

  it('a pergunta da própria partida continua valendo (E262)', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const cancelou = cancelamentos();
    app.draftData = { matchId: 7 };
    app.inDraftPhase = true;
    const saida = app.exitDraft();
    await assenta();

    fixture.detectChanges();
    botao('Cancelar')!.click();
    await saida;

    expect(cancelou).toEqual([7]);
  });

  it('a pergunta do jogo em andamento segue a mesma regra (E262)', async () => {
    const cancelou = cancelamentos();
    let atual = 7;
    const confirmacao = TestBed.inject(ConfirmService) as any;
    confirmacao.currentMatch = () => atual;
    const jogo = TestBed.createComponent(GameInProgressComponent);
    jogo.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [] });
    const saida = jogo.componentInstance.cancelGame();
    await assenta();
    expect(caixa()).not.toBeNull();

    atual = 8;
    confirmacao.recheck?.();
    await saida;

    expect(caixa()).toBeNull();
    expect(cancelou).toEqual([]);
  });

  it('aviso usa a janela do app, nunca a do navegador (E276)', async () => {
    const nativa = spyOn(window, 'alert');
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = null;
    app.openAdjustLpModal();
    app.openChampionshipModal();
    app.settingsForm.ddragonVersion = ' ';
    app.updateDataDragonVersion();

    expect(nativa).not.toHaveBeenCalled();
    expect(document.querySelectorAll('.confirm-dialog').length).toBe(3);
    expect(document.querySelector('.confirm-dialog .dismiss')).toBeNull();
  });

  const fila = (app: any, fixture: any) => {
    app.currentPlayer = ana;
    app.isLoading = false;
    app.currentView = 'queue';
    app.refreshQueueStatus();
    TestBed.inject(HttpTestingController)
      .match((pedido) => pedido.url.includes('/queue/status'))
      .forEach((pedido) => pedido.flush({ playersInQueue: 1, isActive: true, isCurrentPlayerInQueue: false }));
    fixture.detectChanges();
    return fixture.nativeElement.querySelector('.join-btn') as HTMLButtonElement;
  };

  const electron = (contexto: () => unknown) => {
    (window as any).electronAPI = { isElectron: () => false, getSessionContext: contexto };
  };

  it('conta recusada ao abrir: o botão sai do "Verificando" e diz o motivo (E264)', async () => {
    electron(() => recusada);
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    spyOn(app.apiService, 'isElectron').and.returnValue(true);

    const entrar = fila(app, fixture);
    fixture.debugElement.query(By.directive(QueueComponent)).componentInstance.isDiscordConnected.set(true);
    fixture.detectChanges();

    expect(entrar.textContent!.trim()).toBe('Entrar na Fila Discord');
    // E304: o botão fica desligado, com o motivo à vista; outra entrada na fila ainda o diz
    expect(entrar.disabled).toBeTrue();
    expect(fixture.nativeElement.querySelector('.join-blocked').textContent).toContain('aberta em outro computador');
    fixture.debugElement.query(By.directive(QueueComponent)).componentInstance.onJoinQueue();
    fixture.detectChanges();
    expect(caixa()?.textContent).toContain(motivo);
    expect(fixture.nativeElement.querySelector('app-lane-selector .lane-selector-overlay')).toBeNull();
  });

  it('a tela recebe o estado da conta ao abrir e ao recarregar (E263, E264)', () => {
    electron(() => recusada);
    const app = TestBed.createComponent(App).componentInstance as any;
    app.ngOnInit();

    expect(app.lolAccount).toBe('Ana#BR1');
  });

  it('o token digitado não vai para o registro do console (E267)', () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    const linhas: string[] = [];
    spyOn(console, 'log').and.callFake((...dados: unknown[]) => { linhas.push(JSON.stringify(dados)); });
    spyOn(app.apiService, 'getConfigSettings')
      .and.returnValue(of({ settings: { discord_token: '' }, configured: ['discord_token'] }));
    app.currentPlayer = ana;
    app.settingsForm.discordBotToken = 'TOKEN-FICTICIO';
    app.setCurrentView('settings');

    expect(linhas.filter((linha) => linha.includes('TOKEN-FICTICIO')).length).toBe(0);
  });

  it('nenhum registro leva o app inteiro, com o formulário dentro (E267)', () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    const registro = spyOn(console, 'log');
    (window as any).appComponent = app;
    (TestBed.createComponent(MatchFoundComponent).componentInstance as any).identifyCurrentUser();

    expect(registro.calls.allArgs().some((dados) => dados.includes(app))).toBeFalse();
  });

  it('partida parada há 2 horas avisa quem está nela e não sai da tela (E279)', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.gameData = { matchId: 7 };
    app.inGamePhase = true;

    (app.electronEvents as any).gameTimeout.set({ data: { matchId: 7 }, matchId: 7 });
    fixture.detectChanges();
    await assenta();

    expect(caixa()?.textContent).toContain('informe o vencedor ou cancele');
    expect(app.inGamePhase).toBeTrue();
  });

  it('quando a partida cai, a fila é conferida antes de oferecer "Entrar" (E282)', () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    const http = TestBed.inject(HttpTestingController);
    app.currentPlayer = ana;
    app.draftData = { matchId: 7 };
    app.inDraftPhase = true;
    app.queueMembershipKnown.set(true);

    app.handleCancelled({ matchId: 7 });

    expect(app.queueMembershipKnown()).toBeFalse(); // o botão diz "Verificando a fila..."
    http.match((pedido) => pedido.url.includes('/queue/status'))
      .forEach((pedido) => pedido.flush({ playersInQueue: 1, isActive: true, isCurrentPlayerInQueue: true }));
    expect(app._isInQueueSignal()).toBeTrue();
    expect(app.queueMembershipKnown()).toBeTrue();
  });

  it('o tempo que o servidor conta chega à partida já aberta pelo aviso guardado (E338)', async () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = ana;
    app.handleGameStarted({ matchId: 7, gameData: { matchId: 7, elapsedSeconds: 0 } });
    spyOn(app.apiService, 'getMyActiveMatch')
      .and.returnValue(of({ id: 7, matchId: 7, status: 'in_progress', elapsedSeconds: 64 }));

    await app.checkAndRestoreActiveMatch();

    expect(app.gameData.elapsedSeconds).toBe(64);
  });

  it('o aviso de fim de outra partida não fecha a tela nem a pergunta desta; o desta fecha (E363)', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const cancelou = cancelamentos();
    const fim = async (aviso: object) => {
      app.electronEvents.gameEnded.set(aviso);
      fixture.detectChanges();
      await assenta();
    };
    app.currentPlayer = ana;
    app.draftData = { matchId: 8 };
    app.inDraftPhase = true;
    const saida = app.exitDraft();
    await assenta();

    await fim({ matchId: 7 });
    expect(app.inDraftPhase).toBeTrue();
    expect(caixa()).not.toBeNull();

    await fim({ match_id: 8 }); // o monitor do jogo manda só com este nome
    expect(app.inDraftPhase).toBeFalse();
    expect(caixa()).toBeNull();
    await saida;
    expect(cancelou).toEqual([]);
  });
});
