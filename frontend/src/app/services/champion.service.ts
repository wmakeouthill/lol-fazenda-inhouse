import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, of, BehaviorSubject } from 'rxjs';
import { map, catchError, switchMap, tap, timeout } from 'rxjs/operators';
import { ApiService } from './api';
import { DataDragonService } from './data-dragon.service';

const LIST_TIMEOUT_MS = 8000;

/** Sem lista nenhuma, o nome que o servidor mandou na própria ação (E411). */
export function championFromActions(session: any, championId: number): { id: string; key: string; name: string } | null {
  const players = [session?.teams?.blue, session?.teams?.red].flatMap(team => team?.players ?? []);
  const action = [...(session?.phases ?? []), ...(session?.actions ?? []), ...players.flatMap(p => p.actions ?? [])]
    .find(a => String(a?.championId) === String(championId) && a.championName);
  return action ? { id: action.championName, key: String(championId), name: action.championName } : null;
}

export interface ChampionData {
  id: string;
  key: string;
  name: string;
  title: string;
  image: {
    full: string;
    sprite: string;
    group: string;
    x: number;
    y: number;
    w: number;
    h: number;
  };
  tags: string[];
}

export interface ChampionResponse {
  type: string;
  format: string;
  version: string;
  data: { [key: string]: ChampionData };
}

@Injectable({
  providedIn: 'root'
})
export class ChampionService {
  private championsCache = new Map<string, ChampionData>();
  private championsLoaded = false;
  private loadingSubject = new BehaviorSubject<boolean>(false);

  constructor(
    private http: HttpClient,
    private dataDragon: DataDragonService,
    private api: ApiService
  ) { }


  /**
   * Get champion data by ID (number from LCU)
   */
  getChampionById(championId: number): Observable<ChampionData | null> {
    if (this.championsCache.has(championId.toString())) {
      return of(this.championsCache.get(championId.toString())!);
    }

    if (!this.championsLoaded) {
      return this.loadChampions().pipe(
        map(() => this.championsCache.get(championId.toString()) || null)
      );
    }

    return of(null);
  }

  /**
   * Get champion image URL by ID (number from LCU)
   * ✅ Usa image.full do Data Dragon (formato correto: "MasterYi.png")
   */
  getChampionImageUrl(championId: number): string {
    const champion = this.championsCache.get(championId.toString());
    if (champion) {
      // ✅ Usa image.full diretamente do Data Dragon (ex: "MasterYi.png", "Chogath.png")
      return `${this.dataDragon.baseUrl}/img/champion/${champion.image.full}`;
    }
    return `${this.dataDragon.baseUrl}/img/champion/champion_placeholder.png`;
  }

  /**
   * Get champion name by ID
   */
  getChampionName(championId: number): string {
    const champion = this.championsCache.get(championId.toString());
    return champion ? champion.name : `Champion ${championId}`;
  }

  /**
   * Get champion ID by name (case-insensitive)
   * Retorna o ID do Data Dragon (ex: "MasterYi" para Master Yi)
   */
  getChampionIdByName(championName: string): string | null {
    if (!championName) return null;

    // Normalizar o nome: remover espaços e caracteres especiais para busca
    const normalizedSearchName = championName.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();

    // Procurar no cache
    for (const champion of this.championsCache.values()) {
      const normalizedChampionId = champion.id.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();
      const normalizedChampionName = champion.name.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();

      if (normalizedChampionId === normalizedSearchName || normalizedChampionName === normalizedSearchName) {
        // ✅ Retorna o ID original do Data Dragon (sem normalizações)
        return champion.id;
      }
    }

    return null;
  }

  /**
   * Get champion image URL by name
   * ✅ CORREÇÃO: Usar image.full do Data Dragon (sem normalizações)
   */
  getChampionImageUrlByName(championName: string): string {
    if (!championName) {
      return `${this.dataDragon.baseUrl}/img/champion/champion_placeholder.png`;
    }

    // Normalizar o nome para busca: remover espaços e caracteres especiais
    const normalizedSearchName = championName.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();

    // Procurar campeão no cache
    for (const champion of this.championsCache.values()) {
      const normalizedChampionId = champion.id.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();
      const normalizedChampionName = champion.name.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();

      if (normalizedChampionId === normalizedSearchName || normalizedChampionName === normalizedSearchName) {
        // ✅ CORREÇÃO: Usar image.full diretamente do Data Dragon (ex: "MasterYi.png")
        return `${this.dataDragon.baseUrl}/img/champion/${champion.image.full}`;
      }
    }

    // Fallback: tentar com o nome original do Data Dragon
    const championId = this.getChampionIdByName(championName);
    if (championId) {
      // Buscar o campeão pelo ID para pegar o image.full correto
      for (const champion of this.championsCache.values()) {
        if (champion.id === championId) {
          return `${this.dataDragon.baseUrl}/img/champion/${champion.image.full}`;
        }
      }
    }

    return `${this.dataDragon.baseUrl}/img/champion/champion_placeholder.png`;
  }

  /**
   * ✅ NOVO: Obter todos os campeões do cache
   */
  getAllChampions(): ChampionData[] {
    return Array.from(this.championsCache.values());
  }

  /**
   * Load all champions from Data Dragon
   */
  private loadChampions(): Observable<unknown> {
    if (this.championsLoaded) {
      return of(true);
    }

    this.loadingSubject.next(true);

    return this.dataDragon.resolveVersion().pipe(
      switchMap(() => this.http.get<ChampionResponse>(`${this.dataDragon.baseUrl}/data/pt_BR/champion.json`)
        .pipe(timeout(LIST_TIMEOUT_MS))),
      tap(response => {
        console.log('🔍 [ChampionService] Loaded champions from Data Dragon:', Object.keys(response.data).length);

        // Cache champions by their key (ID number)
        Object.values(response.data).forEach(champion => {
          this.championsCache.set(champion.key, champion);
        });
      }),
      catchError(error => {
        console.error('❌ [ChampionService] Error loading champions:', error);
        return of(null);
      }),
      // sem a lista da Riot, ou sem saber a versão (a reserva é velha), o servidor completa (E411, E407)
      switchMap(riot => riot && this.dataDragon.isResolved
        ? of(true)
        : this.loadFromServer().pipe(map(server => !!riot || server))),
      tap(loaded => {
        this.championsLoaded = loaded;
        this.loadingSubject.next(false);
      })
    );
  }

  /** Acrescenta o que falta com a lista do próprio servidor; diz se veio a lista de verdade. */
  private loadFromServer(): Observable<boolean> {
    return this.http.get<any[]>(`${this.api.getBaseUrl()}/champions/`).pipe(
      timeout(LIST_TIMEOUT_MS),
      map(list => {
        // sem imagem é a lista de reserva do servidor: vale para os nomes e pergunta de novo depois
        const version = /\/cdn\/([^/]+)\//.exec(list[0]?.image_url ?? '')?.[1];
        if (version) this.dataDragon.suggestVersion(version);
        for (const champion of list) {
          const key = String(champion.id);
          if (this.championsCache.has(key)) continue;
          this.championsCache.set(key, {
            id: champion.key, key, name: champion.name, title: champion.title, tags: champion.tags,
            image: { full: `${champion.key}.png` },
          } as ChampionData);
        }
        return !!version;
      }),
      catchError(() => of(false))
    );
  }

  /**
   * Check if champions are loaded
   */
  isLoaded(): boolean {
    return this.championsLoaded;
  }

  /**
   * Get loading status
   */
  isLoading(): Observable<boolean> {
    return this.loadingSubject.asObservable();
  }

  /**
   * Preload champions (call this in app initialization)
   */
  preloadChampions(): Observable<boolean> {
    if (this.championsLoaded) {
      return of(true);
    }

    return this.loadChampions().pipe(
      map(() => true),
      catchError(() => of(false))
    );
  }
}
