import { Injectable } from '@angular/core';
import { BehaviorSubject, Observable } from 'rxjs';

/**
 * Serviço centralizado para gerenciar a versão do Data Dragon.
 * 
 * A versão é carregada do backend via /api/config/settings e
 * armazenada em memória para uso em toda a aplicação.
 */
@Injectable({
    providedIn: 'root'
})
export class DataDragonService {
    /** Versão padrão caso não seja possível obter do backend */
    private readonly DEFAULT_VERSION = '15.19.1';

    private _version$ = new BehaviorSubject<string>(this.DEFAULT_VERSION);
    private _initialized = false;

    /** Observable da versão atual do Data Dragon */
    get version$(): Observable<string> {
        return this._version$.asObservable();
    }

    /** Versão atual do Data Dragon (valor síncrono) */
    get version(): string {
        return this._version$.getValue();
    }

    /** URL base do CDN do Data Dragon */
    get baseUrl(): string {
        return `https://ddragon.leagueoflegends.com/cdn/${this.version}`;
    }

    /** Indica se a versão já foi inicializada do backend */
    get isInitialized(): boolean {
        return this._initialized;
    }

    /**
     * Define a versão do Data Dragon.
     * Chamado automaticamente quando as configurações são carregadas do backend.
     */
    setVersion(version: string): void {
        if (version && version.trim()) {
            this._version$.next(version.trim());
            this._initialized = true;
            console.log(`🐉 [DataDragon] Versão definida: ${version}`);
        }
    }

    /**
     * Retorna URL da imagem de um campeão.
     * @param championId ID do campeão no Data Dragon (ex: "MasterYi", "Ahri")
     */
    getChampionImageUrl(championId: string): string {
        if (!championId) {
            return `${this.baseUrl}/img/champion/champion_placeholder.png`;
        }
        return `${this.baseUrl}/img/champion/${championId}.png`;
    }

    /**
     * Retorna URL da imagem de um ícone de perfil.
     * @param iconId ID do ícone (número)
     */
    getProfileIconUrl(iconId: number | string): string {
        const id = iconId || 29;
        return `${this.baseUrl}/img/profileicon/${id}.png`;
    }

    /**
     * Retorna URL da imagem de um item.
     * @param itemId ID do item (número)
     */
    getItemImageUrl(itemId: number): string {
        if (!itemId || itemId === 0) {
            return '';
        }
        return `${this.baseUrl}/img/item/${itemId}.png`;
    }

    /**
     * Retorna URL da imagem de uma spell de invocador.
     * @param spellId ID da spell
     */
    getSummonerSpellUrl(spellId: number): string {
        const spellNames: Record<number, string> = {
            1: 'SummonerBoost', // Cleanse
            3: 'SummonerExhaust',
            4: 'SummonerFlash',
            6: 'SummonerHaste', // Ghost
            7: 'SummonerHeal',
            11: 'SummonerSmite',
            12: 'SummonerTeleport',
            13: 'SummonerMana', // Clarity
            14: 'SummonerDot', // Ignite
            21: 'SummonerBarrier',
            32: 'SummonerSnowball', // Mark (ARAM)
        };
        const spellName = spellNames[spellId] || 'SummonerFlash';
        return `${this.baseUrl}/img/spell/${spellName}.png`;
    }

    /**
     * Retorna URL para splash art de um campeão.
     * @param championKey Chave do campeão (ex: "MasterYi")
     * @param skinNum Número da skin (0 para default)
     */
    getChampionSplashUrl(championKey: string, skinNum: number = 0): string {
        return `https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${championKey}_${skinNum}.jpg`;
    }

    /**
     * Retorna URL para o JSON de dados de campeões.
     * @param locale Locale para os dados (ex: "pt_BR", "en_US")
     */
    getChampionsDataUrl(locale: string = 'pt_BR'): string {
        return `${this.baseUrl}/data/${locale}/champion.json`;
    }
}
