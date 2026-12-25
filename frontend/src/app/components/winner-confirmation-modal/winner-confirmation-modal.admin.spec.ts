import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { WinnerConfirmationModalComponent } from './winner-confirmation-modal.component';

const assenta = () => new Promise((resolver) => setTimeout(resolver));

describe('escolha do vencedor: administrador e contador (E453, E463, E465, E467, E473)', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [WinnerConfirmationModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() =>
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove()));

  it('sem saber se é administrador, não envia; sendo, pede para confirmar de novo', async () => {
    const fixture = TestBed.createComponent(WinnerConfirmationModalComponent);
    const modal = fixture.componentInstance as any;
    fixture.componentRef.setInput('currentPlayer', { gameName: 'Ana', tagLine: 'BR1' });
    fixture.componentRef.setInput('matchId', 7);
    modal.matchOptions.set([{ match: { gameId: 99 }, winningTeam: 'blue' }]);
    modal.selectedMatchIndex.set(0);
    const http = TestBed.inject(HttpTestingController);
    const caixa = () => [...document.querySelectorAll('.confirm-dialog')].pop()?.textContent ?? '';
    const enviados = () => http.match((r) => r.method !== 'GET');
    const confirmar = async (resposta: boolean | null) => {
      void modal.confirmSelection();
      await assenta();
      const pergunta = http.expectOne((r) => r.url.endsWith('/admin/special-user/Ana%23BR1/status'));
      if (resposta === null) pergunta.flush('x', { status: 500, statusText: 'x' });
      else pergunta.flush(resposta);
      await assenta();
    };

    await confirmar(null);
    expect(caixa()).toContain('Não deu para conferir se você é administrador. Tente de novo.');
    expect(enviados()).toEqual([]);

    await confirmar(true);
    expect(caixa()).toContain('Você é administrador: seu voto encerra a partida na hora.');
    expect(modal.isSpecialUser()).toBeTrue();
    expect(enviados()).toEqual([]);

    await confirmar(true); // agora com o aviso à vista
    expect(enviados().map((r) => r.request.method)).toEqual(['POST']);
  });

  const aberta = () => {
    const fixture = TestBed.createComponent(WinnerConfirmationModalComponent);
    fixture.componentRef.setInput('matchId', 7);
    fixture.detectChanges();
    const modal = fixture.componentInstance as any;
    const texto = () => (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ');
    return { fixture, modal, texto };
  };

  it('o administrador não escolhe peso: vê o que o voto faz (E463)', () => {
    const { fixture, modal, texto } = aberta();
    expect(texto()).not.toContain('seu voto encerra');

    modal.isSpecialUser.set(true);
    fixture.detectChanges();
    expect(texto()).toContain('Você é administrador: seu voto encerra a partida na hora.');
    expect(fixture.nativeElement.querySelector('select')).toBeNull();
  });

  it('o contador usa o total que o servidor manda, 6 sem ele (E463)', () => {
    const { fixture, modal, texto } = aberta();
    modal.matchOptions.set([{ match: { gameId: 99 }, winningTeam: 'blue', ourPlayers: { blue: [], red: [] } }]);
    const barra = () => (fixture.nativeElement.querySelector('.vote-progress-bar') as HTMLElement).style.width;
    const aviso = (dados: object) => {
      modal.handleVoteUpdate({ matchId: 7, voteCounts: { 99: 3 }, ...dados });
      fixture.detectChanges();
    };

    aviso({});
    expect(texto()).toContain('3 de 6 votos');
    expect(barra()).toBe('50%');

    aviso({ requiredVotes: 4 });
    expect(texto()).toContain('3 de 4 votos');
    expect(barra()).toBe('75%');

    modal.handleVoteProgress({ matchId: 7, requiredVotes: 5 });
    fixture.detectChanges();
    expect(texto()).toContain('3 de 5 votos');
  });

  const doisCartoes = () => {
    const tela = aberta();
    tela.modal.matchOptions.set([99, 100].map((gameId) =>
      ({ match: { gameId }, winningTeam: 'blue', ourPlayers: { blue: [], red: [] } })));
    tela.fixture.detectChanges();
    const cartoes = () => [...tela.fixture.nativeElement.querySelectorAll('.match-card')]
      .map((cartao) => (cartao as HTMLElement).textContent!);
    return { ...tela, cartoes };
  };

  it('o motivo de não encerrar fica no lugar de "Vinculando...", só no cartão do jogo (E465)', () => {
    const { fixture, modal, cartoes } = doisCartoes();
    // o lcuGameId é o do último voto (100); quem tem os votos, e o motivo, é o 99
    const aviso = (linkReason?: string) => {
      modal.handleVoteUpdate({ matchId: 7, lcuGameId: 100, voteCounts: { 99: 6, 100: 1 }, linkReason });
      fixture.detectChanges();
    };

    aviso();
    expect(cartoes()[0]).toContain('6 de 6 votos');
    expect(cartoes()[0]).not.toContain('Vinculando...');

    aviso('Os relatos do jogo não batem');
    expect(cartoes()[0]).toContain('Os relatos do jogo não batem');
    expect(cartoes()[0]).not.toContain('Vinculando...');
    expect(cartoes()[1]).not.toContain('Os relatos');

    modal.handleVoteProgress({ matchId: 7, votedPlayers: [] }); // aviso de escolha: não fala de jogo
    fixture.detectChanges();
    expect(cartoes()[0]).toContain('Os relatos do jogo não batem');

    aviso();
    expect(cartoes()[0]).not.toContain('Os relatos');
  });

  it('o motivo vai para o cartão do linkGameId que o servidor manda (E465)', () => {
    const { fixture, modal, cartoes } = doisCartoes();
    const motivo = 'Os relatos do jogo não batem';

    modal.handleVoteUpdate({ matchId: 7, lcuGameId: 99, voteCounts: { 99: 6, 100: 1 }, linkGameId: 100, linkReason: motivo });
    fixture.detectChanges();
    expect(cartoes()[1]).toContain(motivo);
    expect(cartoes()[0]).not.toContain(motivo);

    modal.handleVoteProgress({ matchId: 7, linkGameId: 99, linkReason: motivo });
    fixture.detectChanges();
    expect(cartoes()[0]).toContain(motivo);
    expect(cartoes()[1]).not.toContain(motivo);
  });

  it('"Vinculando..." só depois de o servidor dizer que ligou o jogo (E465)', () => {
    for (const ligado of [{ linked: true }, { shouldLink: true }]) {
      const { fixture, modal, cartoes } = doisCartoes();
      const aviso = (dados: object) => {
        modal.handleVoteUpdate({ matchId: 7, lcuGameId: 99, voteCounts: { 99: 6 }, ...dados });
        fixture.detectChanges();
      };
      aviso({ linked: false, shouldLink: false });
      expect(cartoes()[0]).not.toContain('Vinculando...');
      aviso(ligado);
      expect(cartoes()[0]).toContain('Vinculando...');
      expect(cartoes()[1]).not.toContain('Vinculando...');
    }
  });

  it('abre já com o motivo do jogo parado e o tira quando ele deixa de vir (E465)', () => {
    const { fixture, cartoes } = doisCartoes();
    const partida = (id?: number, motivo?: string) => {
      fixture.componentRef.setInput('stuckGameId', id);
      fixture.componentRef.setInput('stuckReason', motivo);
      fixture.detectChanges();
    };

    partida(100, 'Falta o relato do jogo');
    expect(cartoes()[1]).toContain('Falta o relato do jogo');
    expect(cartoes()[0]).not.toContain('Falta o relato');

    partida();
    expect(cartoes()[1]).not.toContain('Falta o relato');
  });

  it('o motivo que vem na resposta do voto também aparece no cartão (E465)', async () => {
    const { fixture, modal, cartoes } = doisCartoes();
    fixture.componentRef.setInput('currentPlayer', { gameName: 'Ana', tagLine: 'BR1' });
    modal.selectedMatchIndex.set(1);
    const http = TestBed.inject(HttpTestingController);

    void modal.confirmSelection();
    await assenta();
    http.expectOne((r) => r.url.endsWith('/status')).flush(false);
    await assenta();
    http.expectOne((r) => r.method === 'POST').flush(
      { success: true, lcuGameId: 100, voteCount: 6, requiredVotes: 6, linkReason: 'Falta o relato do jogo' });
    await assenta();
    fixture.detectChanges();

    expect(cartoes()[1]).toContain('Falta o relato do jogo');
    expect(cartoes()[0]).not.toContain('Falta o relato');
  });

  it('abre com o total da partida, não com 6, até um aviso dizer outro (E467)', () => {
    const { fixture, modal, cartoes } = doisCartoes();
    fixture.componentRef.setInput('totalVotes', 4);
    modal.voteCounts.set(new Map([[99, 3]]));
    modal.updateVoteCountsInOptions();
    fixture.detectChanges();
    expect(cartoes()[0]).toContain('3 de 4 votos');

    modal.handleVoteUpdate({ matchId: 7, voteCounts: { 99: 3 }, requiredVotes: 5 });
    fixture.detectChanges();
    expect(cartoes()[0]).toContain('3 de 5 votos');
  });

  it('sem o total da partida, não afirma 6 no cartão nem na resposta do voto (E485)', async () => {
    const { fixture, modal, cartoes } = doisCartoes();
    fixture.componentRef.setInput('totalVotes', null);
    fixture.componentRef.setInput('currentPlayer', { gameName: 'Ana', tagLine: 'BR1' });
    modal.voteCounts.set(new Map([[99, 3]]));
    modal.updateVoteCountsInOptions();
    fixture.detectChanges();
    expect(cartoes()[0]).toContain('Votos: 3');
    expect(cartoes()[0]).not.toContain('de 6');
    expect(fixture.nativeElement.querySelector('.vote-progress-bar')).toBeNull();

    modal.selectedMatchIndex.set(0);
    const http = TestBed.inject(HttpTestingController);
    void modal.confirmSelection();
    await assenta();
    http.expectOne((r) => r.url.endsWith('/status')).flush(false);
    await assenta();
    http.expectOne((r) => r.method === 'POST').flush({ success: true, lcuGameId: 99, voteCount: 3 });
    await assenta();

    const caixa = [...document.querySelectorAll('.confirm-dialog')].pop()?.textContent ?? '';
    expect(caixa).toContain('Aguardando os votos necessários para finalizar automaticamente.');
  });

  it('a resposta atrasada do voto não traz de volta o motivo que um aviso limpou (E473)', async () => {
    const { fixture, modal, cartoes } = doisCartoes();
    fixture.componentRef.setInput('currentPlayer', { gameName: 'Ana', tagLine: 'BR1' });
    modal.selectedMatchIndex.set(0);
    const http = TestBed.inject(HttpTestingController);

    void modal.confirmSelection();
    await assenta();
    http.expectOne((r) => r.url.endsWith('/status')).flush(false);
    await assenta();
    const voto = http.expectOne((r) => r.method === 'POST');
    // enquanto a resposta não chega, outra pessoa troca de jogo e o aviso já não traz motivo
    modal.handleVoteUpdate({ matchId: 7, lcuGameId: 100, voteCounts: { 99: 5, 100: 1 } });
    voto.flush({ success: true, lcuGameId: 99, voteCount: 6, requiredVotes: 6,
      linkGameId: 99, linkReason: 'Falta o relato do jogo' });
    await assenta();
    fixture.detectChanges();

    expect(cartoes()[0]).not.toContain('Falta o relato');
  });
});
