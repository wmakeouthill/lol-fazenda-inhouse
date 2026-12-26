import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { ApiService } from '../../services/api';
import { ChampionService } from '../../services/champion.service';
import { MatchHistoryComponent } from './match-history';

const SEM_DADOS = 'Dados do LoL indisponíveis';
const jogador = (nome: string, team: number, extra: object = {}) =>
  ({ summonerName: nome, team, championId: 1, championName: 'Annie', ...extra });
const comDados = {
  kills: 4, deaths: 0, assists: 6, goldEarned: 0, champLevel: 11, totalMinionsKilled: 0,
  visionScore: 0, item0: 1001, item6: 3364,
};
const partida = (id: number, extra: object = {}) => ({
  id, createdAt: '2026-12-25T10:00:00Z', duration: 1800, winnerTeam: 'team1',
  lpChanges: { 'Eu#BR1': 10 },
  participantsData: [jogador('Eu#BR1', 1, extra), jogador('Outro#BR1', 2, extra)],
});

describe('histórico da casa com e sem dados do LoL', () => {
  function aba(...partidas: any[]) {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    const api = TestBed.inject(ApiService);
    spyOn(api, 'getCustomMatches').and.returnValue(of({ success: true, matches: partidas }));
    spyOn(api, 'getLCUStatus').and.returnValue(of({}) as any);
    spyOn(TestBed.inject(ChampionService), 'preloadChampions').and.returnValue(of(true));
    const fixture = TestBed.createComponent(MatchHistoryComponent);
    const tela = fixture.componentInstance;
    tela.player = { id: 1, summonerName: 'Eu#BR1', gameName: 'Eu', tagLine: 'BR1' } as any;
    tela.activeTab = 'custom';
    fixture.detectChanges();
    const linhas = () => Array.from(
      fixture.nativeElement.querySelectorAll('.match-item') as NodeListOf<HTMLElement>);
    return { fixture, tela, linhas, texto: (no: Element) => no.textContent!.replaceAll(/\s+/g, ' ') };
  }

  it('com dados mostra os números, também os zeros de verdade, e o item 6', () => {
    const { linhas, texto, fixture } = aba(partida(1, comDados));

    expect(texto(linhas()[0])).toContain('4/0/6');
    expect(texto(linhas()[0])).toContain('Nível 11');
    expect(texto(linhas()[0])).not.toContain(SEM_DADOS);
    const itens = Array.from(linhas()[0].querySelectorAll('.items-grid img'), i => i.getAttribute('alt'));
    expect(itens).toEqual(['Item 1001', 'Item 3364']);

    linhas()[0].querySelector<HTMLButtonElement>('.expand-btn')!.click();
    fixture.detectChanges();
    const cartao = linhas()[0].querySelector('.participant-detailed-card')!;
    expect(texto(cartao)).toContain('0.0k');
    expect(cartao.querySelector('img[alt="Item 3364"]')).not.toBeNull();
  });

  it('sem dados diz que não há, em vez de 0/0/0, ouro zero e nível 18', () => {
    const { linhas, texto, fixture } = aba(partida(1));

    expect(texto(linhas()[0])).toContain(SEM_DADOS);
    expect(texto(linhas()[0])).not.toContain('0/0/0');
    expect(texto(linhas()[0])).not.toContain('Nível');
    expect(texto(linhas()[0])).toContain('+10 LP');

    linhas()[0].querySelector<HTMLButtonElement>('.expand-btn')!.click();
    fixture.detectChanges();
    const cartao = linhas()[0].querySelector('.participant-detailed-card')!;
    expect(texto(cartao)).toContain(SEM_DADOS);
    expect(texto(cartao)).not.toContain('Ouro');
    expect(cartao.querySelector('.champion-level')).toBeNull();
  });

  it('a média de abates, mortes e assistências ignora a partida sem dados', () => {
    const { tela } = aba(partida(1, comDados), partida(2));

    expect(tela.getTabAverageKDA()).toBe('4.0 / 0.0 / 6.0');
    expect(tela.getTabStats().totalWins).toBe(2);
    expect(tela.getWinRate()).toBe('100.0');
  });

  it('só partidas sem dados: a média é um traço', () => {
    expect(aba(partida(1)).tela.getTabAverageKDA()).toBe('—');
  });

  it('números de quem tem outro nome no LoL não são emprestados pelo campeão', () => {
    const doLol = (nome: string) => ({
      participants: [{ participantId: 1, teamId: 100, championId: 1, stats: { kills: 9, goldEarned: 9000 } }],
      participantIdentities: [{ participantId: 1, player: { gameName: nome, tagLine: 'BR1' } }],
    });
    const { tela } = aba(
      { ...partida(1), lcuMatchData: doLol('Visitante') },
      { ...partida(2), lcuMatchData: doLol('Eu') },
    );
    const [deOutro, meu] = tela.customMatches as any[];

    expect([deOutro.team1[0].goldEarned, deOutro.playerStats.hasStats]).toEqual([0, false]);
    expect([meu.team1[0].goldEarned, meu.playerStats.kills]).toEqual([9000, 9]);
  });

  it('sem dados, "Suas Estatísticas Detalhadas" não mostra zeros; com dados, o zero aparece', () => {
    const { linhas, texto, fixture } = aba(partida(1), partida(2, comDados));
    const suas = (linha: number) => {
      linhas()[linha].querySelector<HTMLButtonElement>('.expand-btn')!.click();
      fixture.detectChanges();
      return texto(linhas()[linha].querySelector('.player-detailed-stats')!);
    };

    expect(suas(0)).toContain(SEM_DADOS);
    expect(suas(1)).toContain('Ouro Coletado:0');
    expect(texto(linhas()[0].querySelector('.player-detailed-stats')!)).not.toContain('Ouro Coletado');
  });

  it('o selo de rota é da casa: aparece também sem os dados do LoL', () => {
    const { linhas, texto, fixture } = aba(partida(1, { laneBadge: 'primary' }));

    expect(texto(linhas()[0].querySelector('.kda-section')!)).toContain('Principal');
    linhas()[0].querySelector<HTMLButtonElement>('.expand-btn')!.click();
    fixture.detectChanges();
    const cartao = linhas()[0].querySelector('.participant-detailed-card')!;
    expect(texto(cartao)).toContain('Principal');
    expect(texto(cartao)).not.toContain('KDA');
  });

  it('sem dados do LoL a duração é um traço, na lista e no detalhe', () => {
    const { linhas, texto, fixture } = aba(
      { ...partida(1), duration: 9 }, { ...partida(2, comDados), duration: 9 });
    const duracoes = (linha: number) => {
      linhas()[linha].querySelector<HTMLButtonElement>('.expand-btn')!.click();
      fixture.detectChanges();
      return [
        texto(linhas()[linha].querySelector('.match-duration')!).trim(),
        texto(linhas()[linha].querySelector('.match-metadata')!).includes('Duração:—'),
      ];
    };

    expect(duracoes(0)).toEqual(['—', true]);
    expect(duracoes(1)).toEqual(['0m 9s', false]);
  });

  const lpPorPartida = (no: HTMLElement) => Array.from(no.querySelectorAll('.performance-card'))
    .find(card => card.querySelector('h4')!.textContent === 'LP por Partida')!
    .querySelector('.performance-value')!.textContent!.trim();

  it('LP por partida é a média do LP que a casa gravou', () => {
    const { fixture } = aba(
      { ...partida(1), lpChanges: { 'Eu#BR1': 12 } },
      { ...partida(2), lpChanges: { 'Eu#BR1': -7 } },
      { ...partida(3), lpChanges: {} },
    );

    expect(lpPorPartida(fixture.nativeElement)).toBe('2.5');
  });

  it('onde não há LP conhecido, um traço em vez de 0.0', () => {
    const { fixture, tela, texto } = aba({ ...partida(1), lpChanges: {} });
    expect(lpPorPartida(fixture.nativeElement)).toBe('—');

    // o histórico do LoL não informa LP
    tela.riotMatches = [(tela as any).mapLCUMatchToModel({
      gameId: 7, gameCreation: 1, gameDuration: 60,
      participants: [{ participantId: 1, teamId: 100, championId: 1, stats: { kills: 1 } }],
      participantIdentities: [{ participantId: 1, player: { gameName: 'Eu', tagLine: 'BR1' } }],
    })];
    tela.activeTab = 'riot';
    fixture.changeDetectorRef.markForCheck();
    fixture.detectChanges();

    expect(lpPorPartida(fixture.nativeElement)).toBe('—');
    const total = Array.from(fixture.nativeElement.querySelectorAll('.summary-card') as NodeListOf<HTMLElement>)
      .map(card => texto(card).trim()).find(card => card.endsWith('LP Total'));
    expect(total).toBe('— LP Total');
  });

  it('em janela estreita nada sai do cartão, e o nível fica junto do campeão', () => {
    const quadro = window.frameElement as HTMLElement; // o iframe do Karma: a largura vale para @media
    const cheia = { ...comDados, doubleKills: 2, firstBloodKill: true, laneBadge: 'primary' };
    const { fixture, linhas } = aba(partida(1, cheia), partida(2));
    linhas()[0].querySelector<HTMLButtonElement>('.expand-btn')!.click();
    fixture.detectChanges();
    const tela = fixture.nativeElement as HTMLElement;
    const dentro = (no: Element, fora: Element) => {
      const [a, b] = [no.getBoundingClientRect(), fora.getBoundingClientRect()];
      return a.left >= b.left && a.right <= b.right && a.top >= b.top && a.bottom <= b.bottom;
    };
    try {
      for (const largura of [768, 769, 900, 992, 1280]) {
        quadro.style.width = `${largura}px`;
        tela.style.cssText = `display:block;width:${largura - 111}px`; // as margens do app
        expect(window.innerWidth).toBe(largura);
        const lista = tela.querySelector('.match-list')!;
        expect(lista.scrollWidth).withContext(`${largura}px`).toBeLessThanOrEqual(lista.clientWidth);
        const nivel = lista.querySelector('.champion-details .champion-level')!;
        expect(dentro(nivel, nivel.parentElement!)).withContext(`nível em ${largura}px`).toBeTrue();
      }
    } finally {
      quadro.style.width = '100%';
    }
  });

  it('o KDA da lista é o mesmo do detalhe: sem mortes, abates + assistências', () => {
    const { linhas, texto, fixture } = aba(
      partida(1, comDados), partida(2, { ...comDados, kills: 0, assists: 0 }));
    const kdas = (linha: number) => {
      linhas()[linha].querySelector<HTMLButtonElement>('.expand-btn')!.click();
      fixture.detectChanges();
      return [
        texto(linhas()[linha].querySelector('.kda-section .kda-ratio')!).trim(),
        texto(linhas()[linha].querySelector('.participant-detailed-card .kda-ratio')!).trim(),
      ];
    };

    expect(kdas(0)).toEqual(['10.00 KDA', '10.00:1 KDA']);
    expect(kdas(1)).toEqual(['0.00 KDA', '0.00:1 KDA']);
  });

  it('o total da aba da casa soma LP e se chama LP Total', () => {
    const { fixture, texto } = aba(partida(1), partida(2));
    const cartoes = fixture.nativeElement.querySelectorAll('.summary-card') as NodeListOf<HTMLElement>;

    expect(texto(cartoes[3]).trim()).toBe('+20 LP Total');
  });

  /** Põe o iframe do Karma (vale para @media) e a tela na largura, descontadas as margens do app. */
  function naLargura(tela: HTMLElement, largura: number) {
    (window.frameElement as HTMLElement).style.width = `${largura}px`;
    tela.style.cssText = `display:block;width:${largura - 111}px`;
    expect(window.innerWidth).toBe(largura);
  }

  afterEach(() => (window.frameElement as HTMLElement).style.width = '100%');

  it('sem dados, o selo de rota do detalhe tem o tamanho de sempre e o aviso cabe numa linha', () => {
    const { fixture, linhas } = aba(
      partida(1, { ...comDados, laneBadge: 'primary' }), partida(2, { laneBadge: 'primary' }));
    for (const linha of linhas()) linha.querySelector<HTMLButtonElement>('.expand-btn')!.click();
    fixture.detectChanges();
    const cartoes = (linha: number) =>
      Array.from(linhas()[linha].querySelectorAll<HTMLElement>('.participant-detailed-card'));
    // onde o selo fica dentro do cartão, e de que largura
    const selo = (cartao: HTMLElement) => {
      const [s, c] = [cartao.querySelector('.lane-badge-detailed')!, cartao]
        .map(no => no.getBoundingClientRect());
      return [Math.round(s.left - c.left), Math.round(s.width)];
    };

    for (const largura of [768, 1280]) {
      naLargura(fixture.nativeElement, largura);
      const [comLol] = cartoes(0);
      for (const semLol of cartoes(1)) {  // um de cada time
        expect(selo(semLol)).withContext(`${largura}px`).toEqual(selo(comLol));
        const aviso = semLol.querySelector('.no-stats')!.getBoundingClientRect();
        expect(aviso.height).withContext(`aviso em ${largura}px`).toBeLessThan(24);
      }
      expect(selo(comLol)[1]).withContext(`${largura}px`).toBeLessThanOrEqual(90);
    }
  });

  it('em 500 a lista mostra o bloco do KDA, o aviso e o selo, com os itens em 4 + 3', () => {
    const itens = Object.fromEntries([0, 1, 2, 3, 4, 5, 6].map(i => [`item${i}`, 1001]));
    const { fixture, linhas } = aba(
      partida(1, { ...comDados, ...itens, laneBadge: 'primary' }), partida(2, { laneBadge: 'primary' }));
    naLargura(fixture.nativeElement, 500);

    for (const linha of linhas()) {
      const bloco = linha.querySelector('.kda-section')!.getBoundingClientRect();
      const fora = linha.getBoundingClientRect();
      expect(bloco.width).toBeGreaterThan(0);
      expect(bloco.left >= fora.left && bloco.right <= fora.right).withContext('bloco cortado').toBeTrue();
      expect(linha.scrollWidth).toBeLessThanOrEqual(linha.clientWidth);
    }
    const porLinha = new Map<number, number>();
    for (const vaga of Array.from(linhas()[0].querySelectorAll('.item-slot'))) {
      const topo = Math.round(vaga.getBoundingClientRect().top);
      porLinha.set(topo, (porLinha.get(topo) ?? 0) + 1);
    }
    expect([...porLinha.values()]).toEqual([4, 3]);
  });
});
