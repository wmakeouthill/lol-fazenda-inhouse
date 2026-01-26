import { useCallback, useRef, useEffect } from 'react';

// Map of sound keys to file paths
const SOUNDS = {
    matchFound: '/assets/sounds/match-found.mp3',
    draftStart: '/assets/sounds/draft-start.mp3',
    // turnStart: '/assets/sounds/turn-start.mp3',
    // championLock: '/assets/sounds/lock.mp3',
    // ... add others as files are migrated
};

export function useAudio() {
    const audioRef = useRef<HTMLAudioElement | null>(null);
    const loopRef = useRef<boolean>(false);

    useEffect(() => {
        audioRef.current = new Audio();

        return () => {
            if (audioRef.current) {
                audioRef.current.pause();
                audioRef.current = null;
            }
        };
    }, []);

    const play = useCallback((soundKey: keyof typeof SOUNDS | string, loop = false, volume = 0.5) => {
        if (!audioRef.current) return;

        const src = SOUNDS[soundKey as keyof typeof SOUNDS] || soundKey;

        // If already playing same sound, don't restart if loop is true (keep bgm going)
        if (loop && loopRef.current && audioRef.current.src.includes(src) && !audioRef.current.paused) {
            return;
        }

        audioRef.current.src = src;
        audioRef.current.loop = loop;
        audioRef.current.volume = volume;
        loopRef.current = loop;

        audioRef.current.play().catch(err => {
            console.warn('Audio play failed (user interaction required first?)', err);
        });
    }, []);

    const stop = useCallback(() => {
        if (audioRef.current) {
            audioRef.current.pause();
            audioRef.current.currentTime = 0;
            loopRef.current = false;
        }
    }, []);

    const stopDraftMusic = () => stop();
    const stopMatchFound = () => stop();

    // Legacy support wrappers
    const playMatchFound = () => play('matchFound', true, 0.6);
    const playDraftMusic = () => play('draftStart', true, 0.3);

    return {
        play,
        stop,
        playMatchFound,
        stopMatchFound,
        playDraftMusic,
        stopDraftMusic
    };
}
