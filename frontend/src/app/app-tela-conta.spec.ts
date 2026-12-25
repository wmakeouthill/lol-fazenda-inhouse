import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { throwError } from 'rxjs';
import { App } from './app';
import { DashboardComponent } from './components/dashboard/dashboard';
import { DraftConfirmationModalComponent } from './components/draft/draft-confirmation-modal';
import { MatchFoundComponent } from './components/match-found/match-found';
import { QueueComponent } from './components/queue/queue';
import { ChampionService } from './services/champion.service';

const ana = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
const conta = (situacao: string, nome = 'Ana#BR1') => ({
  situacao,
  summonerName: situacao === 'aceita' ? nome : null,
  customSessionId: situacao === 'aceita' ? 's' : null,
  recusada: situacao === 'recusada' ? nome : null,
});

describe('A tela diz o que está acontecendo com a conta (E304, E305)', () => {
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
    sessionStorage.removeItem('trocandoConta');
  });

  function abrir() {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    spyOn(app, 'addNotification');
    const recarregar = spyOn(app, 'reloadApp');
    app.currentPlayer = ana;
    app.isLoading = false;
    app.currentView = 'queue';
    const tela = fixture.nativeElement as HTMLElement;
    const mostrar = () => {
      fixture.changeDetectorRef.markForCheck();
      fixture.detectChanges();
    };
    const topo = () => tela.querySelector('.status-indicators')!.textContent!;
    return { fixture, app, tela, mostrar, topo, recarregar };
  }

  it('E304: conta recusada mantém o aviso na tela e desliga o "Entrar na Fila", com o motivo', () => {
    const { fixture, app, tela, mostrar } = abrir();
    app.refreshQueueStatus();
    TestBed.inject(HttpTestingController)
      .match((pedido) => pedido.url.includes('/queue/status'))
      .forEach((pedido) => pedido.flush({ playersInQueue: 0, isActive: true, isCurrentPlayerInQueue: false }));
    mostrar();
    fixture.debugElement.query(By.directive(QueueComponent)).componentInstance.isDiscordConnected.set(true);
    app.showAccount(conta('aceita'));
    mostrar();
    const entrar = () => tela.querySelector<HTMLButtonElement>('.join-btn')!;
    expect(entrar().disabled).toBeFalse();

    app.showAccount(conta('recusada'));
    mostrar();

    expect(tela.querySelector('.aviso-conta')!.textContent).toContain('aberta em outro computador');
    expect(entrar().disabled).toBeTrue();
    expect(tela.querySelector('.join-blocked')!.textContent).toContain('aberta em outro computador');

    app.showAccount(conta('aceita'));
    mostrar();
    expect(tela.querySelector('.aviso-conta')).toBeNull();
    expect(entrar().disabled).toBeFalse();
  });

  it('E305: antes da primeira resposta o topo não diz "Offline" nem "Desconectado"', () => {
    const { mostrar, topo } = abrir();
    mostrar();

    expect(topo()).not.toContain('Offline');
    expect(topo()).not.toContain('Desconectado');
  });

  it('E305: trocando de conta, o topo diz isso, inclusive depois de recarregar', () => {
    const { app, mostrar, topo, recarregar } = abrir();
    app.lcuAnswered = true;
    app.isConnected = true;
    app.showAccount(conta('aceita'));
    mostrar();
    expect(topo()).toContain('LoL Offline');

    app.showAccount(conta('confirmando'));
    mostrar();
    expect(topo()).toContain('Trocando de conta');
    expect(topo()).not.toContain('Offline');

    app.showAccount(conta('aceita', 'Bia#BR1'));
    expect(recarregar).toHaveBeenCalled();

    // o app recarregado
    const depois = abrir();
    depois.mostrar();
    expect(depois.topo()).toContain('Trocando de conta');

    depois.app.lolRespondeu({ isConnected: true });
    depois.mostrar();
    expect(depois.topo()).toContain('LoL Cliente');
    expect(depois.topo()).not.toContain('Trocando');
    expect(sessionStorage.getItem('trocandoConta')).toBeNull();
  });

  it('E305: se o LoL não responde de verdade depois da troca, o topo diz "Offline"', async () => {
    sessionStorage.setItem('trocandoConta', '1');
    const { app, mostrar, topo } = abrir();
    app.currentPlayer = null;
    spyOn(app.apiService, 'getCurrentPlayerDetails').and.returnValue(throwError(() => new Error('LCU fora')));
    let esperas = 0;
    spyOn(app, 'sleep').and.callFake(async () => {
      if (++esperas === 3) app.currentPlayer = ana; // encerra a insistência
    });

    await app.tryGetCurrentPlayerDetails();
    mostrar();

    expect(topo()).not.toContain('Trocando');
    expect(topo()).toContain('LoL Offline');
  });

  it('E305: conta recusada na troca volta a mostrar o estado real do LoL', () => {
    const { app, mostrar, topo } = abrir();
    app.lcuAnswered = true;
    app.showAccount(conta('aceita'));
    app.showAccount(conta('confirmando'));
    app.showAccount(conta('recusada'));
    mostrar();

    expect(topo()).not.toContain('Trocando');
    expect(topo()).toContain('LoL Offline');
  });
});

describe('Prazo vencido e dados que não se inventam (E306 a E308)', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  });

  it('E307: sem tempo confirmado, os botões do aceite ficam desligados mesmo com a rede de volta', () => {
    const fixture = TestBed.createComponent(MatchFoundComponent);
    fixture.componentRef.setInput('matchData', {
      matchId: 7,
      phase: 'match_found',
      acceptanceTimer: 0,
      teams: { blue: { players: [] }, red: { players: [] } },
    });
    fixture.componentRef.setInput('isVisible', true);
    fixture.componentRef.setInput('offline', false);
    fixture.detectChanges();
    const botoes = [...(fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('.action-buttons button')];

    expect(botoes.map((b) => b.disabled)).toEqual([true, true]);
    fixture.destroy();
  });

  const nome = 'WWWWWWWWWWWWWW01#BR1';
  function confirmacao(deadline: number) {
    (TestBed.inject(ChampionService) as any).championsCache = new Map();
    const jogador = { summonerName: nome, teamIndex: 0, actions: [] };
    const fixture = TestBed.createComponent(DraftConfirmationModalComponent);
    const entradas = {
      session: {
        id: 7, matchId: 7, actions: [], phases: [], blueTeam: [jogador], redTeam: [],
        teams: { blue: { players: [jogador] }, red: { players: [] } },
      },
      currentPlayer: { summonerName: nome },
      isVisible: true,
      deadline,
    };
    for (const [chave, valor] of Object.entries(entradas)) fixture.componentRef.setInput(chave, valor);
    fixture.detectChanges();
    return { fixture, tela: fixture.nativeElement as HTMLElement };
  }

  it('E307: confirmação com o prazo vencido não deixa confirmar', () => {
    const { fixture, tela } = confirmacao(Date.now() - 1000);

    expect(tela.querySelector<HTMLButtonElement>('.btn-confirm')!.disabled).toBeTrue();
    fixture.destroy();
  });

  it('E306: a tag do nome não quebra no meio', () => {
    const { fixture, tela } = confirmacao(Date.now() + 60000);
    const tag = tela.querySelector<HTMLElement>('.player-tag')!;

    expect(tag.textContent).toBe('#BR1');
    expect(getComputedStyle(tag).whiteSpace).toBe('nowrap');
    expect(tela.querySelector('.player-name')!.textContent).toContain(nome);
    fixture.destroy();
  });

  it('E308: "MMR Mais Alto" é o recorde salvo; sem ele, o quadro some', () => {
    const fixture = TestBed.createComponent(DashboardComponent);
    spyOn(fixture.componentInstance, 'loadRecentMatches');
    const tela = fixture.nativeElement as HTMLElement;

    fixture.componentInstance.player = { ...ana, currentMMR: 1200 } as any;
    fixture.detectChanges();
    expect(tela.textContent).not.toContain('MMR Mais Alto');

    fixture.componentRef.setInput('player', { ...ana, currentMMR: 1200, customPeakMmr: 1430 });
    fixture.detectChanges();
    expect(tela.textContent).toContain('MMR Mais Alto');
    expect(tela.textContent).toContain('1430');
    fixture.destroy();
  });
});
