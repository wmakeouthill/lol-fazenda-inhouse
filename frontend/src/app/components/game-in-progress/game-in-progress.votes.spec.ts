import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { App } from '../../app';
import { ApiService } from '../../services/api';
import { GameInProgressComponent } from './game-in-progress';

const ana = { gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1' };
const assenta = () => new Promise((resolver) => setTimeout(resolver));
const lado = (...voters: string[]) => ({ votes: voters.length, voters });
const nomes = (quantos: number, base: string) => Array.from({ length: quantos }, (_, i) => `${base}${i}#BR1`);
const placar = (revision: number, extra: Record<string, unknown> = {}) =>
  ({ required: 6, revision, blue: lado(), red: lado(), cancel: lado(), ...extra });

describe('partida em andamento: votos dos 10 (P24h)', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [GameInProgressComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() =>
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove()));

  function tela(decisionVotes?: unknown) {
    const fixture = TestBed.createComponent(GameInProgressComponent);
    const saidas = jasmine.createSpy('saida da partida');
    fixture.componentInstance.onGameCancel.subscribe(saidas);
    fixture.componentInstance.onGameComplete.subscribe(saidas);
    fixture.componentRef.setInput('currentPlayer', ana);
    fixture.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [], decisionVotes });
    fixture.detectChanges();
    const http = TestBed.inject(HttpTestingController);
    const escolhas = () => {
      fixture.detectChanges();
      return Array.from(fixture.nativeElement.querySelectorAll('.decision-choice'), (item: any) =>
        item.textContent.replace(/\s+/g, ' ').trim());
    };
    const botao = (indice: number) =>
      fixture.nativeElement.querySelectorAll('.decision-choice button')[indice] as HTMLButtonElement;
    const cancelar = () => fixture.nativeElement.querySelector('.action-buttons button') as HTMLButtonElement;
    const votos = () => http.match((r) => r.url.endsWith('/match/7/vote'));
    const administrador = async (e: boolean) => {
      await assenta();
      http.expectOne((r) => r.url.includes('/admin/special-user/')).flush(e);
      await assenta();
    };
    const aviso = (dados: unknown) =>
      document.dispatchEvent(new CustomEvent('matchVoteProgress', { detail: dados }));
    return { fixture, http, escolhas, botao, cancelar, votos, administrador, aviso, saidas };
  }

  const caixa = () => document.querySelector('.confirm-dialog')?.textContent?.replace(/\s+/g, ' ') ?? '';
  const responder = (texto: string) =>
    [...document.querySelectorAll<HTMLButtonElement>('.confirm-dialog button')]
      .find((b) => b.textContent!.trim() === texto)!.click();

  it('V6 e V11: ao reabrir mostra placar, nomes, quantos faltam e o próprio voto', () => {
    const { fixture, escolhas, cancelar } = tela(placar(10, {
      blue: lado(...nomes(5, 'Azul')), cancel: lado(...nomes(4, 'Canc'), 'ana#br1'),
    }));

    expect(escolhas()[0]).toContain('Azul venceu: 5 de 6');
    expect(escolhas()[0]).toContain('Falta 1');
    expect(escolhas()[0]).toContain('Azul0#BR1, Azul1#BR1');
    expect(escolhas()[1]).toContain('Vermelho venceu: 0 de 6');
    expect(escolhas()[2]).toContain('Cancelar: 5 de 6');
    expect(escolhas()[2]).toContain('Retirar meu voto');
    expect(cancelar().textContent).toContain('Retirar voto de cancelar');
    fixture.destroy();
  });

  it('V17: aviso atrasado, repetido ou de outra partida não muda o placar', () => {
    const { fixture, escolhas, aviso } = tela(placar(4, { blue: lado('Bia#BR1', 'Cai#BR1') }));

    aviso({ matchId: 7, decisionVotes: placar(3, { blue: lado('Bia#BR1') }) });
    aviso({ matchId: 7, decisionVotes: placar(4, { blue: lado() }) });
    aviso({ matchId: 8, decisionVotes: placar(9, { blue: lado(...nomes(5, 'Outra')) }) });
    expect(escolhas()[0]).toContain('Azul venceu: 2 de 6');

    aviso({ matchId: 7, decisionVotes: placar(5, { blue: lado('Bia#BR1', 'Cai#BR1', 'Dan#BR1') }) });
    expect(escolhas()[0]).toContain('Azul venceu: 3 de 6');

    fixture.componentRef.setInput('gameData', { matchId: 8, team1: [], team2: [] });
    expect(escolhas()[0]).toContain('Azul venceu: 0 de 6');
    fixture.destroy();
  });

  it('vota pela rota de voto, retira com o mesmo botão e a resposta move o placar', async () => {
    const { fixture, escolhas, botao, votos, administrador, saidas } = tela();

    botao(0).click();
    await administrador(false);
    const voto = votos();
    expect(voto.map((p) => [p.request.method, p.request.body]))
      .toEqual([['POST', { summonerName: 'Ana#BR1', choice: 'blue' }]]);
    voto[0].flush({ success: true, closed: false, decisionVotes: placar(1, { blue: lado('Ana#BR1') }) });
    await assenta();
    expect(escolhas()[0]).toContain('Azul venceu: 1 de 6');
    expect(escolhas()[0]).toContain('Retirar meu voto');

    botao(0).click();
    await assenta();
    const retirada = votos();
    expect(retirada.map((p) => p.request.body)).toEqual([{ summonerName: 'Ana#BR1', choice: null }]);
    retirada[0].flush({ success: true, closed: false, decisionVotes: placar(2) });
    await assenta();
    expect(escolhas()[0]).toContain('Azul venceu: 0 de 6');
    expect(saidas).not.toHaveBeenCalled();
    fixture.destroy();
  });

  it('o botão "Cancelar Partida" vota para cancelar e não derruba a partida de um jogador só', async () => {
    const { fixture, http, cancelar, votos, administrador, saidas } = tela();

    cancelar().click();
    await administrador(false);
    expect(caixa()).toContain('6 votos');
    responder('Votar para cancelar');
    await assenta();

    const voto = votos();
    expect(voto.map((p) => p.request.body)).toEqual([{ summonerName: 'Ana#BR1', choice: 'cancel' }]);
    // o 6º voto fecha no servidor; quem tira os 10 da tela é o aviso dele, uma vez só
    voto[0].flush({ success: true, closed: true, decisionVotes: placar(6, { cancel: lado(...nomes(6, 'C')) }) });
    await assenta();
    expect(saidas).not.toHaveBeenCalled();
    expect(http.match((r) => r.url.includes('/match/7/cancel'))).toEqual([]);
    fixture.destroy();
  });

  it('administrador lê que decide sozinho antes de votar', async () => {
    const { fixture, botao, votos, administrador } = tela();

    botao(1).click();
    await administrador(true);
    expect(caixa()).toContain('decide sozinho');
    responder('Voltar');
    await assenta();
    expect(votos()).toEqual([]);

    botao(2).click();
    await administrador(true);
    expect(caixa()).toContain('decide sozinho');
    responder('Cancelar partida');
    await assenta();
    expect(votos().map((p) => p.request.body)).toEqual([{ summonerName: 'Ana#BR1', choice: 'cancel' }]);
    fixture.destroy();
  });

  it('recusa do servidor aparece com o texto dele', async () => {
    const { fixture, botao, votos, administrador } = tela();

    botao(0).click();
    await administrador(false);
    votos()[0].flush({ detail: 'A partida não está em andamento' }, { status: 409, statusText: 'Conflict' });
    await assenta();

    expect(caixa()).toContain('A partida não está em andamento');
    expect(botao(0).disabled).toBeFalse();
    fixture.destroy();
  });
});

describe('App: o placar chega a quem caiu e voltou (V11)', () => {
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
  });

  it('já na partida, o retrato do servidor entrega o placar novo sem refazer a tela', async () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = ana;
    app.inGamePhase = true;
    const antes = { matchId: 7, team1: [], team2: [], elapsedSeconds: 500, decisionVotes: placar(2) };
    app.gameData = antes;
    const retrato = { id: 7, matchId: 7, status: 'in_progress', elapsedSeconds: 10 };
    const ativa = spyOn(TestBed.inject(ApiService), 'getMyActiveMatch');

    ativa.and.returnValue(of({ ...retrato, decisionVotes: placar(2) }));
    await app.checkAndRestoreActiveMatch();
    expect(app.gameData).toBe(antes);

    ativa.and.returnValue(of({ ...retrato, decisionVotes: placar(3, { cancel: lado('Bia#BR1') }) }));
    await app.checkAndRestoreActiveMatch();

    expect(app.gameData.decisionVotes.revision).toBe(3);
    expect(app.gameData.elapsedSeconds).toBe(500);
  });
});
