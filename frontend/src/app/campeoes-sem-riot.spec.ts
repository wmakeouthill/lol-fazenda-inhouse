import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { DraftanyModalComponent } from './components/draft/draft-champion-modal';
import { DraftConfirmationModalComponent } from './components/draft/draft-confirmation-modal';
import { DraftPickBanComponent } from './components/draft/draft-pick-ban';
import { ChampionService } from './services/champion.service';
import { DataDragonService } from './services/data-dragon.service';

/** O que o servidor responde em /api/champions/. */
const doServidor = (versao: string, ...nomes: [number, string, string][]) => nomes.map(([id, key, name]) => ({
  id, key, name, title: '', tags: ['Mage'],
  image_url: `https://ddragon.leagueoflegends.com/cdn/${versao}/img/champion/${key}.png`,
}));

describe('Campeões quando a lista da Riot não carrega (E411, E407)', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    delete (window as any).electronAPI;
    TestBed.configureTestingModule({
      imports: [DraftanyModalComponent, DraftConfirmationModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  const cai = (parte: string) => http.match((r) => r.url.includes(parte))
    .forEach((pedido) => pedido.error(new ProgressEvent('error')));
  const riotFora = () => { cai('/api/versions.json'); cai('/champion.json'); };
  const servidorResponde = (lista: unknown) => http.match((r) => r.url.endsWith('/champions/'))
    .forEach((pedido) => pedido.flush(lista as any));

  const confirmacao = (championId: string, championName: string) => {
    const acoes = (type: string) => [{ type, championId, championName, byPlayer: 'Ana#BR1', status: 'completed', team: 1 }];
    const sessao = {
      id: 7, matchId: 7, actions: acoes('pick'), phases: acoes('pick'),
      blueTeam: [{ summonerName: 'Ana#BR1', teamIndex: 0, actions: acoes('pick') }], redTeam: [],
      teams: {
        blue: { allBans: [championId], players: [{ summonerName: 'Ana#BR1', teamIndex: 0, actions: acoes('pick') }] },
        red: { allBans: [], players: [] },
      },
    };
    const fixture = TestBed.createComponent(DraftConfirmationModalComponent);
    fixture.componentRef.setInput('session', sessao);
    fixture.componentRef.setInput('currentPlayer', { summonerName: 'Ana#BR1' });
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();
    return fixture;
  };

  it('com o servidor no ar, dá para escolher o campeão e a confirmação mostra o nome', async () => {
    const escolha = TestBed.createComponent(DraftanyModalComponent);
    escolha.componentRef.setInput('session', { phases: [{ type: 'pick' }], currentAction: 0 });
    escolha.componentRef.setInput('isVisible', true);
    const escolhidos: any[] = [];
    escolha.componentInstance.onanySelected.subscribe((c) => escolhidos.push(c));
    escolha.detectChanges();
    riotFora();
    servidorResponde(doServidor('16.24.1', [103, 'Ahri', 'Ahri'], [36, 'DrMundo', 'Dr. Mundo']));
    escolha.detectChanges();

    const tela = escolha.nativeElement as HTMLElement;
    const cartoes = Array.from(tela.querySelectorAll<HTMLElement>('.modal-champion-card'));
    expect(cartoes.map((c) => c.textContent!.trim()).sort()).toEqual(['Ahri', 'Dr. Mundo']);
    cartoes.find((c) => c.textContent!.includes('Dr. Mundo'))!.click();
    escolha.detectChanges();
    tela.querySelector<HTMLButtonElement>('.confirm-btn')!.click();
    expect(escolhidos.length).toBe(1);
    expect(TestBed.inject(DataDragonService).version).toBe('16.24.1');

    const fim = confirmacao('36', 'Dr. Mundo').nativeElement as HTMLElement;
    expect(fim.querySelector('.champion-name')?.textContent).toContain('Dr. Mundo');
    expect(fim.querySelector<HTMLImageElement>('img.ban-img')?.src).toContain('/16.24.1/img/champion/DrMundo.png');
    escolha.destroy();
  });

  it('com as duas listas fora, vale o nome que o servidor mandou na ação; imagem quebrada vira o desenho local', () => {
    const fixture = confirmacao('36', 'Dr. Mundo');
    riotFora();
    servidorResponde([]);
    fixture.detectChanges();

    const tela = fixture.nativeElement as HTMLElement;
    expect(tela.querySelector('.champion-name')?.textContent).toContain('Dr. Mundo');
    expect(tela.querySelector<HTMLImageElement>('img.ban-img')?.alt).toBe('Dr. Mundo');
    const imagem = tela.querySelector<HTMLImageElement>('img.ban-img')!;
    imagem.dispatchEvent(new Event('error'));
    expect(imagem.src).toContain('assets/images/champion-placeholder.svg');

    const draft = TestBed.createComponent(DraftPickBanComponent).componentInstance;
    draft.session.set({ phases: [{ type: 'ban', team: 1, championId: '36', championName: 'Dr. Mundo' }] });
    expect(draft.getTeamBans('blue').map((c) => c.name)).toEqual(['Dr. Mundo']);
    fixture.destroy();
  });

  it('E407: sem a lista de versões, o campeão novo e a versão vêm do servidor', () => {
    const service = TestBed.inject(ChampionService);
    service.preloadChampions().subscribe();
    cai('/api/versions.json');
    http.expectOne((r) => r.url.endsWith('/champion.json')).flush({
      data: { Ahri: { id: 'Ahri', key: '103', name: 'Ahri', image: { full: 'Ahri.png' }, tags: [] } },
    });
    servidorResponde(doServidor('16.24.1', [103, 'Ahri', 'Ahri'], [950, 'Novo', 'Campeão Novo']));

    expect(service.getChampionName(950)).toBe('Campeão Novo');
    expect(service.getChampionImageUrl(950)).toContain('/16.24.1/img/champion/Novo.png');
    expect(service.isLoaded()).toBeTrue();
  });
});
