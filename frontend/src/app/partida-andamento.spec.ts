import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { GameInProgressComponent } from './components/game-in-progress/game-in-progress';
import { ChampionService } from './services/champion.service';

// Partida em andamento ao reabrir o app (E324, E326)
describe('Partida em andamento', () => {
  const inicio = new Date('2026-12-25T12:00:00Z');
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    jasmine.clock().install();
    jasmine.clock().mockDate(inicio);
    await TestBed.configureTestingModule({
      imports: [GameInProgressComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    jasmine.clock().uninstall();
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  function reaberta(dados: any) {
    const campeoes = new Subject<any>();
    let chegaram = false;
    const servico = TestBed.inject(ChampionService);
    spyOn(servico, 'getChampionById').and.returnValue(campeoes);
    spyOn(servico, 'getChampionName').and.callFake((id: number) => chegaram ? `Campeao ${id}` : `Champion ${id}`);
    const fixture = TestBed.createComponent(GameInProgressComponent);
    fixture.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [], ...dados });
    fixture.detectChanges();
    const texto = () => (fixture.nativeElement.textContent as string).replace(/\s+/g, ' ');
    const chegar = () => {
      chegaram = true;
      campeoes.next({});
      jasmine.clock().tick(1100);
      fixture.detectChanges();
    };
    return { fixture, texto, chegar };
  }

  it('E324: sem os campeões ainda, diz "Carregando", nunca "não selecionado" nem ban genérico', () => {
    const jogador = { summonerName: 'Ana#BR1', actions: [{ type: 'pick', championId: 32 }] };
    const { fixture, texto, chegar } = reaberta({ team1: [jogador], team2: [{ summonerName: 'Bia#BR1' }], blueBans: [1] });

    expect(texto()).toContain('Carregando campeão');
    expect(texto()).not.toContain('não selecionado');
    expect(fixture.nativeElement.querySelector('.ban-champion').textContent.trim()).toBe('Carregando…');

    chegar();
    expect(texto()).toContain('Campeao 32');
    expect(fixture.nativeElement.querySelector('.ban-champion').textContent.trim()).toBe('Campeao 1');
    expect(texto()).toContain('Campeão não selecionado'); // a Bia não escolheu mesmo
    fixture.destroy();
  });

  // o draft guardado pelo servidor traz o nome em cada ação (E425)
  const acao = (type: string, team: number, championId: number, championName: string) =>
    ({ type, team, championId, championName, status: 'completed' });
  const acoes = [acao('ban', 1, 1, 'Annie'), acao('ban', 2, 2, 'Olaf'), acao('pick', 1, 32, 'Amumu')];

  for (const [onde, extra] of [['só nas ações', {}], ['também em blueBans/redBans', { blueBans: [1], redBans: [2] }]] as const) {
    it(`E425: sem a lista da Riot, bans e escolhas usam o nome que o servidor mandou (${onde})`, () => {
      const { fixture, texto, chegar } = reaberta({
        team1: [{ summonerName: 'Ana#BR1', championId: 32 }], team2: [{ summonerName: 'Bia#BR1' }],
        pickBanData: { actions: acoes, phases: acoes }, ...extra,
      });
      (TestBed.inject(ChampionService).getChampionName as jasmine.Spy).and.callFake((id: number) => `Champion ${id}`);
      chegar(); // a carga terminou sem a lista

      const bans = Array.from(fixture.nativeElement.querySelectorAll('.ban-item'), (b: any) => b.textContent.trim());
      expect(bans).toEqual(['Annie', 'Olaf']);
      expect(texto()).toContain('🏆 Amumu');
      fixture.destroy();
    });
  }

  it('E326: a duração continua do tempo que o servidor conta, sem recomeçar em 0:00', () => {
    const { fixture, texto } = reaberta({
      team1: [{ summonerName: 'Ana#BR1' }], team2: [{ summonerName: 'Bia#BR1' }], pickBanData: { elapsedSeconds: 754 },
    });

    expect(texto()).toMatch(/Duração: ?12:34/);
    jasmine.clock().tick(2000);
    fixture.detectChanges();
    expect(texto()).toMatch(/Duração: ?12:36/);
    fixture.destroy();
  });

  // o app.js reenvia o "jogo começou" com o tempo de quando ele chegou (E338)
  it('E338: para a mesma partida vale o maior tempo do servidor, em qualquer ordem', () => {
    const times = { team1: [{ summonerName: 'Ana#BR1' }], team2: [{ summonerName: 'Bia#BR1' }] };
    const { fixture, texto } = reaberta({ ...times, elapsedSeconds: 0 });
    const chega = (matchId: number, elapsedSeconds: number) => {
      fixture.componentRef.setInput('gameData', { matchId, ...times, elapsedSeconds });
      fixture.detectChanges();
    };

    chega(7, 64);
    expect(texto()).toMatch(/Duração: ?1:04/);
    chega(7, 0);
    jasmine.clock().tick(2000);
    fixture.detectChanges();
    expect(texto()).toMatch(/Duração: ?1:06/);

    chega(8, 5); // outra partida não herda o relógio da anterior
    expect(texto()).toMatch(/Duração: ?0:05/);
    fixture.destroy();
  });
});
