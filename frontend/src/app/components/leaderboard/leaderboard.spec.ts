import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { ChampionService } from '../../services/champion.service';
import { LeaderboardComponent } from './leaderboard';

/** E452: a tabela cabe no espaço que a tela do app dá, sem rolagem lateral e sem quebrar os dados. */
describe('ranking: cabe na largura', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LeaderboardComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    spyOn(TestBed.inject(ChampionService), 'preloadChampions').and.returnValue(of(true));
  });

  const jogadores = Array.from({ length: 3 }, (_, i) => ({
    summonerName: `WWWWWWWWWWWWWW0${i}#BRAZL`, customLp: -1000, customMmr: 1190, customWins: 100,
    customGamesPlayed: 100, avgKills: 12, avgDeaths: 10, avgAssists: 15, kdaRatio: 12.5,
    avg_gold: 15800, avg_damage: 124500, avg_cs: 231.5, favoriteChampion: 'Aurelion Sol', favoriteChampionGames: 100,
    customRankName: 'Fazendeiro Lendário', // elo sem imagem: aparece o nome
  }));

  async function tela(largura: number) {
    const fixture = TestBed.createComponent(LeaderboardComponent);
    fixture.componentInstance.canRecalculate = true;
    const moldura = document.body.appendChild(document.createElement('div'));
    moldura.style.width = `${largura}px`;
    moldura.appendChild(fixture.nativeElement);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController).match((r) => r.url.includes('participants-leaderboard'))[0]
      .flush({ success: true, data: jogadores });
    await fixture.whenStable();
    await new Promise((resolver) => setTimeout(resolver));
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    return {
      moldura,
      sobra: () => {
        const direita = moldura.getBoundingClientRect().right;
        const partes = el.querySelectorAll('.leaderboard-table, .leaderboard-header, .leaderboard-header *');
        return Math.round(Math.max(...Array.from(partes, (p) => p.getBoundingClientRect().right - direita)));
      },
      colunas: () => Array.from(el.querySelectorAll<HTMLElement>('.table-header th'))
        .filter((th) => th.offsetParent).length,
      seloNaCaixa: () => Array.from(el.querySelectorAll<HTMLElement>('.rank-tier-fallback'))
        .every((selo) => {
          const texto = document.createRange();
          texto.selectNodeContents(selo);
          return texto.getBoundingClientRect().width <= selo.parentElement!.getBoundingClientRect().width + 0.5;
        }),
      emUmaLinha: () => Array.from(el.querySelectorAll<HTMLElement>(
        '.summoner-name, .lp-col, .mmr-col, .games-total, .winrate-value, .kda-values, .stat-item'))
        .filter((texto) => texto.offsetParent && texto.tagName !== 'TH' && texto.tagName !== 'TD')
        .every((texto) => texto.getClientRects().length === 1
          && texto.getBoundingClientRect().height < 2 * parseFloat(getComputedStyle(texto).fontSize) + 8),
    };
  }

  // largura útil dentro do app = janela menos as margens e a barra de rolagem
  for (const [janela, largura, colunas] of [[1920, 1840, 9], [1280, 1200, 9], [1024, 944, 9], [768, 690, 6]]) {
    it(`janela de ${janela}: sem rolagem lateral, com nome de 16 letras e LP negativo`, async () => {
      const { moldura, sobra, colunas: visiveis, emUmaLinha, seloNaCaixa } = await tela(largura);
      expect(sobra()).toBeLessThanOrEqual(0);
      expect(visiveis()).toBe(colunas);
      expect(emUmaLinha()).toBeTrue();
      expect(seloNaCaixa()).toBeTrue();
      moldura.remove();
    });
  }
});
