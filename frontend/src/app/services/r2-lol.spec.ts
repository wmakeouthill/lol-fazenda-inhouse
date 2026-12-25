import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { firstValueFrom } from 'rxjs';
import { ApiService } from './api';
import { ChampionService } from './champion.service';
import { DataDragonService } from './data-dragon.service';

const VERSIONS = 'https://ddragon.leagueoflegends.com/api/versions.json';
const champions = (version: string) => `https://ddragon.leagueoflegends.com/cdn/${version}/data/pt_BR/champion.json`;

describe('LoL na tela (E208, E221)', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    delete (window as any).electronAPI;
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
  });

  it('E208: sem configuração, o draft usa a versão mais nova, a mesma do servidor', () => {
    TestBed.inject(ChampionService).preloadChampions().subscribe();

    http.expectOne(VERSIONS).flush(['16.24.1', '15.19.1']);

    http.expectOne(champions('16.24.1')).flush({ data: {} });
    expect(TestBed.inject(DataDragonService).version).toBe('16.24.1');
  });

  it('E208: a versão configurada vale e não é trocada pela mais nova', () => {
    const dragon = TestBed.inject(DataDragonService);
    dragon.setVersion('15.1.1');

    TestBed.inject(ChampionService).preloadChampions().subscribe();

    http.expectNone(VERSIONS);
    http.expectOne(champions('15.1.1'));
  });

  it('E208: configuração que chega durante a consulta vence', () => {
    TestBed.inject(ChampionService).preloadChampions().subscribe();

    TestBed.inject(DataDragonService).setVersion('15.1.1');
    http.expectOne(VERSIONS).flush(['16.24.1']);

    http.expectOne(champions('15.1.1'));
  });

  it('E208: sem a lista de versões, usa a reserva e pergunta de novo na próxima', () => {
    const dragon = TestBed.inject(DataDragonService);
    const reserva = dragon.version;
    const service = TestBed.inject(ChampionService);
    service.preloadChampions().subscribe();
    http.expectOne(VERSIONS).error(new ProgressEvent('error'));
    http.expectOne(champions(reserva)).error(new ProgressEvent('error'));

    service.preloadChampions().subscribe();

    http.expectOne(VERSIONS);
  });

  it('E221: no navegador, o que só o LoL do jogador responde não vira pedido ao servidor', async () => {
    const api = TestBed.inject(ApiService);
    for (const call of [api.getLCUMatchHistory(), api.getLCUGameDetails(1), api.getCurrentSummonerFromLCU()]) {
      await expectAsync(firstValueFrom(call)).toBeRejectedWithError(/só .* no app/);
    }
    http.expectNone(() => true);
    for (const gone of ['getCurrentPlayerDebug', 'createLobby', 'invitePlayers']) {
      expect((api as any)[gone]).withContext(gone).toBeUndefined();
    }
  });

  it('E221: a situação do LoL que o servidor manda é entendida pela tela', async () => {
    const status = firstValueFrom(TestBed.inject(ApiService).getLCUStatus());

    http.expectOne((r) => r.url.endsWith('/lcu/status')).flush({ connected: true });

    expect((await status).isConnected).toBeTrue();
  });
});
