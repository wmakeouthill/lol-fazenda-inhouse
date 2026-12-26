import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { of } from 'rxjs';
import { App } from '../../app';
import { ApiService } from '../../services/api';
import { WinnerConfirmationModalComponent } from '../winner-confirmation-modal/winner-confirmation-modal.component';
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

  function tela(decisionVotes?: unknown, team1: unknown[] = [], team2: unknown[] = [], extra: object = {}) {
    const fixture = TestBed.createComponent(GameInProgressComponent);
    const saidas = jasmine.createSpy('saida da partida');
    fixture.componentInstance.onGameComplete.subscribe(saidas);
    fixture.componentRef.setInput('currentPlayer', ana);
    fixture.componentRef.setInput('gameData', { matchId: 7, team1, team2, decisionVotes, ...extra });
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

  it('E504: com o peso do administrador passando do mínimo, o placar não diz "8 de 6"', () => {
    const { fixture, escolhas } = tela(placar(10, { blue: lado(...nomes(8, 'Azul')), red: lado(...nomes(6, 'Verm')) }));

    expect(escolhas()[0]).toContain('Azul venceu: 8 votos (mínimo 6)');
    expect(escolhas()[1]).toContain('Vermelho venceu: 6 de 6');
    fixture.destroy();
  });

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

  it('E437/E475: a barra e os ícones contam quem informou o jogo do LoL, não os votos à mão', () => {
    const nicks = nomes(10, 'Jog');
    const jogadores = nicks.map((summonerName) => ({ summonerName, championName: 'Ahri' }));
    const votosAMao = placar(10, { blue: lado(...nicks.slice(0, 5)), red: lado(...nicks.slice(5)) });
    const { fixture, aviso } = tela(votosAMao, jogadores.slice(0, 5), jogadores.slice(5));
    const texto = () => {
      fixture.detectChanges();
      return fixture.nativeElement.querySelector('.vote-progress-card').textContent.replace(/\s+/g, ' ').trim();
    };
    const icones = () => Array.from(fixture.nativeElement.querySelectorAll('.status-icon'), (icone: any) =>
      [icone.getAttribute('role'), icone.getAttribute('title'), icone.getAttribute('aria-label')].join('|'));
    const nasDez = (frase: string) => Array(10).fill(`img|${frase}|${frase}`);

    expect(texto()).toBe('Jogo do LoL 0 de 10 jogadores já informaram o jogo');
    expect(icones()).toEqual(nasDez('Ainda não informou o jogo do LoL'));

    aviso({ matchId: 7, votedPlayers: nicks.slice(0, 1) });
    expect(texto()).toBe('Jogo do LoL 1 de 10 jogadores já informou o jogo');

    aviso({ matchId: 7, votedPlayers: nicks });
    expect(texto()).toContain('Todos os jogadores já informaram o jogo!');
    expect(texto()).toContain(
      'Se a partida não fechar sozinha, votem em “Azul venceu” ou “Vermelho venceu”, em Encerrar por voto.');
    expect(texto()).not.toMatch(/votaram|votação/i);
    expect(icones()).toEqual(nasDez('Já informou o jogo do LoL'));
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
    expect(escolhas()[0]).toContain('Carregando votos...'); // o placar da 7 não vale para a 8
    fixture.destroy();
  });

  it('vota pela rota de voto, retira com o mesmo botão e a resposta move o placar', async () => {
    const { fixture, escolhas, botao, votos, administrador, saidas } = tela(placar(0));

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
    expect(botao(0).disabled).toBeFalse();
    fixture.destroy();
  });

  it('E453: sem saber se é administrador, o voto não sai; o clique seguinte funciona', async () => {
    const { fixture, http, botao, cancelar, votos, administrador } = tela(placar(0));

    for (const clicar of [() => botao(0).click(), () => cancelar().click()]) {
      clicar();
      await assenta();
      http.expectOne((r) => r.url.includes('/admin/special-user/')).flush('x', { status: 500, statusText: 'x' });
      await assenta();

      expect(caixa()).toContain('Não deu para conferir se você é administrador. Tente de novo.');
      expect(caixa()).not.toContain('6 votos');
      expect(votos()).toEqual([]);
      responder('OK');
      await assenta();
    }

    botao(0).click();
    await administrador(false);
    expect(votos().map((p) => p.request.body)).toEqual([{ summonerName: 'Ana#BR1', choice: 'blue' }]);
    fixture.destroy();
  });

  it('E465: a janela do vencedor recebe o jogo parado que veio com a partida', () => {
    const parado = { linkGameId: 99, linkReason: 'Falta o relato do jogo' };
    const { fixture } = tela(undefined, [], [], { pickBanData: parado });
    (fixture.componentInstance as any).showWinnerConfirmationModal.set(true);
    fixture.detectChanges();
    const janela = fixture.debugElement.query(By.directive(WinnerConfirmationModalComponent)).componentInstance as any;

    expect(janela.linkReason()).toEqual({ gameId: 99, text: 'Falta o relato do jogo' });

    // o retrato seguinte não traz mais: o da abertura, em `pickBanData`, não volta
    fixture.componentRef.setInput('gameData', {
      matchId: 7, team1: [], team2: [], pickBanData: parado, linkGameId: undefined, linkReason: undefined });
    fixture.detectChanges();
    expect(janela.linkReason()).toBeNull();
    fixture.destroy();
  });

  it('E450: "Votar" e "Vincular Partida" seguem o padrão dos outros botões, com foco e desligado visíveis', () => {
    const { fixture, botao, cancelar } = tela(placar(1));
    document.body.appendChild(fixture.nativeElement);
    fixture.detectChanges();
    const vincular = fixture.nativeElement.querySelector('.retry-detection-btn') as HTMLButtonElement;
    const cores = (b: HTMLElement) => {
      const estilo = getComputedStyle(b);
      return [estilo.backgroundColor, estilo.color, estilo.borderTopColor, estilo.borderTopStyle];
    };

    const padrao = document.body.appendChild(document.createElement('button'));
    padrao.className = 'btn btn-secondary'; // o botão escuro do app, de `styles.scss`
    expect(cores(botao(0))).toEqual(cores(padrao));
    expect(cores(vincular)).toEqual(cores(padrao));
    padrao.remove();
    for (const b of [botao(0), vincular, cancelar()]) {
      b.style.transition = 'none'; // senão o contorno é lido no meio da animação do `.btn`
      b.focus({ focusVisible: true } as FocusOptions);
      expect([getComputedStyle(b).outlineStyle, getComputedStyle(b).outlineWidth]).toEqual(['solid', '2px']);
    }
    botao(0).disabled = true;
    expect(getComputedStyle(botao(0)).cursor).toBe('not-allowed');
    fixture.nativeElement.remove();
    fixture.destroy();
  });

  it('E467: a janela do vencedor começa com o total de votos da partida', () => {
    const { fixture } = tela(placar(1, { required: 4 }));
    (fixture.componentInstance as any).showWinnerConfirmationModal.set(true);
    fixture.detectChanges();
    const janela = fixture.debugElement.query(By.directive(WinnerConfirmationModalComponent)).componentInstance as any;

    expect(janela.requiredVotes()).toBe(4);
    fixture.destroy();
  });

  it('E455: ao reabrir, a barra e os ícones começam do que já foi relatado', () => {
    const nicks = nomes(10, 'Jog');
    const jogadores = () => nicks.map((summonerName) => ({ summonerName, championName: 'Ahri' }));
    const team1 = jogadores().slice(0, 5);
    const team2 = jogadores().slice(5);
    // a partida restaurada entrega o retrato do servidor em `pickBanData`
    const { fixture } = tela(undefined, team1, team2, { pickBanData: { votedPlayers: nicks.slice(0, 5) } });
    const barra = () => {
      fixture.detectChanges();
      return fixture.nativeElement.querySelector('.progress-text').textContent.replace(/\s+/g, ' ').trim();
    };
    const lidos = () =>
      fixture.nativeElement.querySelectorAll('.status-icon[title="Já informou o jogo do LoL"]').length;
    const retrato = (dados: object) =>
      fixture.componentRef.setInput('gameData', { matchId: 7, team1, team2, ...dados });

    expect(barra()).toBe('5 de 10 jogadores já informaram o jogo');
    expect(lidos()).toBe(5);

    retrato({ votedPlayers: nicks.slice(0, 2) }); // atrasado: não apaga o que já se mostrou
    expect(barra()).toBe('5 de 10 jogadores já informaram o jogo');
    retrato({ votedPlayers: [nicks[7]] });
    expect(barra()).toBe('6 de 10 jogadores já informaram o jogo');
    retrato({}); // servidor sem o campo
    expect(barra()).toBe('6 de 10 jogadores já informaram o jogo');
    expect(lidos()).toBe(6);

    fixture.componentRef.setInput('gameData', { matchId: 8, team1: jogadores(), team2: [] });
    expect(barra()).toBe('Carregando votos...'); // nada se sabe da partida 8
    fixture.destroy();
  });

  describe('E477: a tela abriu sem o placar', () => {
    const nicks = nomes(10, 'Jog');
    const jogadores = () => nicks.map((summonerName) => ({ summonerName, championName: 'Ahri' }));
    const semPlacar = () => tela(undefined, jogadores().slice(0, 5), jogadores().slice(5));
    const consultas = (http: HttpTestingController) => http.match((r) => r.url.endsWith('/queue/my-active-match'));
    const barra = (fixture: any) => {
      fixture.detectChanges();
      return fixture.nativeElement.querySelector('.progress-text').textContent.replace(/\s+/g, ' ').trim();
    };
    const retrato = { id: 7, matchId: 7, status: 'in_progress' };

    it('diz que está carregando, trava os botões e pede o placar na hora', () => {
      const { fixture, http, escolhas, botao, cancelar } = semPlacar(); // o aviso de início não traz placar
      const [consulta, ...outras] = consultas(http); // o portão: a resposta só sai quando o teste mandar
      expect(outras).toEqual([]);
      expect(consulta?.request.params.get('summonerName')).toBe('Ana#BR1');

      expect(escolhas()).toEqual(['Azul venceuCarregando votos... Votar',
        'Vermelho venceuCarregando votos... Votar', 'CancelarCarregando votos... Votar']);
      expect([botao(0), botao(1), botao(2), cancelar()].map((b) => b.disabled)).toEqual([true, true, true, true]);
      expect(barra(fixture)).toBe('Carregando votos...');

      consulta?.flush({ ...retrato, decisionVotes: placar(3, { blue: lado('Ana#BR1') }),
        votedPlayers: nicks.slice(0, 1) });
      expect(escolhas()[0]).toContain('Azul venceu: 1 de 6');
      expect(escolhas()[0]).toContain('Faltam 5');
      expect(escolhas()[0]).toContain('Retirar meu voto');
      expect([botao(0), cancelar()].map((b) => b.disabled)).toEqual([false, false]);
      expect(barra(fixture)).toBe('1 de 10 jogadores já informou o jogo');
      fixture.destroy();
    });

    it('servidor antigo, que não manda o placar, não prende a tela nem inventa número', () => {
      const { fixture, http, escolhas, botao, cancelar } = semPlacar();
      consultas(http)[0]?.flush(retrato);

      expect(escolhas()).toEqual(['Azul venceu Votar', 'Vermelho venceu Votar', 'Cancelar Votar']);
      expect([botao(0), cancelar()].map((b) => b.disabled)).toEqual([false, false]);
      expect(barra(fixture)).toBe('0 de 10 jogadores já informaram o jogo');

      fixture.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [] });
      fixture.detectChanges();
      expect(consultas(http)).toEqual([]);
      fixture.destroy();
    });

    it('com o servidor subindo, pede de novo até responder', fakeAsync(() => {
      const { fixture, http, escolhas, botao } = semPlacar();
      consultas(http)[0]?.flush('x', { status: 503, statusText: 'x' });
      expect(botao(0).disabled).toBeTrue();

      tick(3000);
      consultas(http)[0]?.flush({ ...retrato, decisionVotes: placar(1) });
      expect(escolhas()[0]).toContain('Azul venceu: 0 de 6');
      expect(botao(0).disabled).toBeFalse();
      fixture.destroy();
      discardPeriodicTasks();
    }));

    // barra, contador do topo (janela do vencedor aberta) e rótulo dos 10 ícones
    const relatos = ({ fixture }: ReturnType<typeof tela>) => {
      (fixture.componentInstance as any).showWinnerConfirmationModal.set(true);
      const linha = barra(fixture);
      const topo = fixture.nativeElement.querySelector('.progress-status-header').textContent.replace(/\s+/g, ' ').trim();
      const icones = new Set(Array.from(fixture.nativeElement.querySelectorAll('.status-icon'),
        (icone: any) => icone.getAttribute('title')));
      return [linha, topo, ...icones];
    };
    const semRelatos = Array(3).fill('Votos ainda não recebidos');

    // E479: toda resposta sem placar para a partida solta os botões; o placar que chegar depois vale
    const liberada = (vista: ReturnType<typeof tela>) => {
      const { escolhas, botao, cancelar } = vista;
      expect(escolhas()).toEqual(['Azul venceu Votar', 'Vermelho venceu Votar', 'Cancelar Votar']);
      expect([botao(0), botao(1), botao(2), cancelar()].map((b) => b.disabled)).toEqual([false, false, false, false]);
      expect(relatos(vista)).toEqual(semRelatos); // E483: sem resposta, não se sabe quem informou
    };

    it('E483: zero só depois de os relatos desta partida chegarem', () => {
      const vista = semPlacar();
      consultas(vista.http)[0]?.flush(null);
      vista.aviso({ matchId: 8, votedPlayers: [] }); // de outra partida
      expect(relatos(vista)).toEqual(semRelatos);

      vista.fixture.componentRef.setInput('gameData',
        { matchId: 7, team1: jogadores().slice(0, 5), team2: jogadores().slice(5), votedPlayers: [] });
      expect(relatos(vista)).toEqual(
        ['0 de 10 jogadores já informaram o jogo', '0/10 (0%)', 'Ainda não informou o jogo do LoL']);
      vista.fixture.destroy();
    });

    it('E485: sem placar, a tela não afirma 6 votos nem promete que dá para retirar', async () => {
      const vista = semPlacar();
      const { fixture, http, cancelar, votos, administrador, aviso } = vista;
      const texto = () => {
        fixture.detectChanges();
        return (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ');
      };
      expect(texto()).toContain('vale com os votos necessários'); // ainda carregando
      consultas(http)[0]?.flush(null);
      expect(texto()).toContain('vale com os votos necessários');
      (fixture.componentInstance as any).showWinnerConfirmationModal.set(true);
      fixture.detectChanges();
      const janela = fixture.debugElement.query(By.directive(WinnerConfirmationModalComponent)).componentInstance as any;
      expect(janela.requiredVotes()).toBeNull();

      cancelar().click();
      await administrador(false);
      expect(caixa()).toContain('Ela é cancelada com os votos necessários.');
      expect(caixa()).not.toMatch(/6 votos|retirar/);
      responder('Voltar');
      await assenta();
      expect(votos()).toEqual([]);

      aviso({ matchId: 7, decisionVotes: placar(2, { required: 4 }) });
      expect(texto()).toContain('vale com 4 votos');
      expect(janela.requiredVotes()).toBe(4);
      fixture.destroy();
    });

    for (const [caso, resposta] of [
      ['vazia, como a de quem está numa partida simulada sem vaga', null],
      ['de outra partida', { id: 8, matchId: 8, status: 'in_progress', decisionVotes: placar(9, { blue: lado('Bia#BR1') }) }],
      ['em outra etapa', { ...retrato, status: 'draft' }],
    ] as const) {
      it(`E479: resposta ${caso} não prende os botões nem inventa placar`, () => {
        const vista = semPlacar();
        consultas(vista.http)[0]?.flush(resposta);
        liberada(vista);

        vista.aviso({ matchId: 7, decisionVotes: placar(2, { blue: lado('Bia#BR1') }) });
        expect(vista.escolhas()[0]).toContain('Azul venceu: 1 de 6');
        vista.fixture.destroy();
      });
    }

    for (const status of [401, 404, 500]) {
      it(`E479: ${status} repetido solta os botões depois de três tentativas`, fakeAsync(() => {
        const vista = semPlacar();
        for (const tentativa of [1, 2, 3]) {
          expect(vista.botao(0).disabled).withContext(`antes da tentativa ${tentativa}`).toBeTrue();
          consultas(vista.http)[0]?.flush('x', { status, statusText: 'x' });
          vista.fixture.detectChanges();
          tick(3000);
        }
        liberada(vista);
        expect(consultas(vista.http)).toEqual([]); // a consulta periódica do app segue dali
        vista.fixture.destroy();
        discardPeriodicTasks();
      }));
    }

    it('E479: a resposta pedida para a partida anterior não solta nem prende a atual', () => {
      const { fixture, http, escolhas, botao } = semPlacar();
      const [anterior] = consultas(http);
      fixture.componentRef.setInput('gameData', { matchId: 8, team1: [], team2: [] });
      fixture.detectChanges();

      expect(anterior.cancelled).toBeTrue();
      const atual = http.match((r) => r.url.endsWith('/queue/my-active-match'));
      expect(atual.length).toBe(1);
      expect(botao(0).disabled).toBeTrue();
      atual[0]?.flush({ id: 8, matchId: 8, status: 'in_progress', decisionVotes: placar(1) });
      expect(escolhas()[0]).toContain('Azul venceu: 0 de 6');
      fixture.destroy();
    });

    it('E481: o contador do topo também não diz zero sem saber', () => {
      const { fixture, http } = semPlacar();
      (fixture.componentInstance as any).showWinnerConfirmationModal.set(true);
      const topo = () => {
        fixture.detectChanges();
        return fixture.nativeElement.querySelector('.progress-status-header').textContent.replace(/\s+/g, ' ').trim();
      };

      expect(topo()).toBe('Carregando votos...');
      consultas(http)[0]?.flush({ ...retrato, decisionVotes: placar(1), votedPlayers: nicks.slice(0, 5) });
      expect(topo()).toBe('5/10 (50%)');
      fixture.destroy();
    });
  });

  it('o botão "Cancelar Partida" vota para cancelar e não derruba a partida de um jogador só', async () => {
    const { fixture, http, cancelar, votos, administrador, saidas } = tela(placar(0));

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
    fixture.detectChanges();
    expect(cancelar().disabled).toBeFalse(); // a tela segue de pé, à espera do aviso
    expect(http.match((r) => r.url.includes('/match/7/cancel'))).toEqual([]);
    fixture.destroy();
  });

  for (const [caso, board] of [
    ['a partida só pede 1 voto', placar(0, { required: 1 })],
    ['falta só o seu para cancelar', placar(5, { cancel: lado(...nomes(5, 'C')) })],
  ] as const) {
    it(`E495: quando ${caso}, a pergunta do cancelar não fala em retirar`, async () => {
      const { fixture, cancelar, administrador } = tela(board);

      cancelar().click();
      await administrador(false);
      expect(caixa()).toContain('O seu voto basta: ela é cancelada na hora.');
      expect(caixa()).not.toMatch(/retirar|1 votos/);
      responder('Voltar');
      await assenta();
      fixture.destroy();
    });
  }

  it('E495: com 1 voto necessário, o texto da tela diz que encerra na hora e não fala em retirar', () => {
    const { fixture } = tela(placar(0, { required: 1 }));
    const texto = fixture.nativeElement.querySelector('.decision-choices')!
      .parentElement!.querySelector('.setting-description')!.textContent!.replace(/\s+/g, ' ').trim();

    expect(texto).toBe('Não achou o jogo no histórico do LoL? Votem no vencedor ou no cancelamento: '
      + '1 voto basta e encerra a partida na hora.');
    fixture.destroy();
  });

  it('administrador lê que decide sozinho antes de votar', async () => {
    const { fixture, botao, votos, administrador } = tela(placar(0));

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
    const { fixture, botao, votos, administrador } = tela(placar(0));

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

  it('E465: a consulta periódica leva o jogo parado à tela e o tira quando deixa de vir', async () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = ana;
    app.inGamePhase = true;
    app.gameData = { matchId: 7, team1: [], team2: [], elapsedSeconds: 500,
      pickBanData: { linkGameId: 99, linkReason: 'A' } };
    const retrato = { id: 7, matchId: 7, status: 'in_progress', elapsedSeconds: 10 };
    const ativa = spyOn(TestBed.inject(ApiService), 'getMyActiveMatch');
    const consultar = async (dados: object) => {
      ativa.and.returnValue(of({ ...retrato, ...dados }));
      await app.checkAndRestoreActiveMatch();
    };

    const aberto = app.gameData;
    await consultar({ linkGameId: 99, linkReason: 'A' });
    expect(app.gameData).toBe(aberto);

    await consultar({});
    expect('linkReason' in app.gameData).toBeTrue();
    expect(app.gameData.linkReason).toBeUndefined();
    expect(app.gameData.linkGameId).toBeUndefined();

    await consultar({ linkGameId: 100, linkReason: 'B' });
    expect([app.gameData.linkGameId, app.gameData.linkReason]).toEqual([100, 'B']);
    const mostrado = app.gameData;
    await consultar({ linkGameId: 100, linkReason: 'B' });
    expect(app.gameData).toBe(mostrado);
  });

  it('E455: a consulta periódica leva os relatos novos à tela', async () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = ana;
    app.inGamePhase = true;
    app.gameData = { matchId: 7, team1: [], team2: [], elapsedSeconds: 500 };
    const retrato = { id: 7, matchId: 7, status: 'in_progress', elapsedSeconds: 10 };
    const ativa = spyOn(TestBed.inject(ApiService), 'getMyActiveMatch');
    const consultar = async (dados: object) => {
      ativa.and.returnValue(of({ ...retrato, ...dados }));
      await app.checkAndRestoreActiveMatch();
    };

    await consultar({ votedPlayers: ['Bia#BR1', 'Cai#BR1'] });
    expect(app.gameData.votedPlayers).toEqual(['Bia#BR1', 'Cai#BR1']);

    const mostrado = app.gameData;
    await consultar({ votedPlayers: ['Bia#BR1'] }); // atrasado
    await consultar({}); // servidor sem o campo
    expect(app.gameData).toBe(mostrado);
  });
});
