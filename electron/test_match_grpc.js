
const GrpcManager = require('./src/grpc/grpc_manager');

(async () => {
    console.log('Testing MatchService via gRPC...');

    // Init with localhost
    GrpcManager.init('localhost:50052');

    // Wait for connection
    console.log('Waiting for connection...');
    let tries = 0;
    await new Promise((resolve, reject) => {
        const interval = setInterval(() => {
            if (GrpcManager.isConnected) {
                clearInterval(interval);
                resolve();
            }
            tries++;
            if (tries > 20) {
                clearInterval(interval);
                reject(new Error("Timeout waiting for connection"));
            }
        }, 500);
    });
    console.log('Connected!');

    const summonerName = "TestMatchUser";
    const dummyMatchId = "dummy-match-uuid";

    // Call AcceptMatch
    try {
        console.log(`Attempting to accept match ${dummyMatchId} as ${summonerName}...`);
        const response = await GrpcManager.acceptMatch(dummyMatchId, summonerName);
        console.log('Accept Match Response:', response);
    } catch (e) {
        // Expected error: Match not found
        console.log('Accept Match Result (Expected Error):', e.message);
        if (e.message.includes("NOT_FOUND") || e.code === 5) {
            console.log("SUCCESS: Server correctly returned NOT_FOUND for dummy match.");
        } else {
            console.warn("WARNING: Unexpected error code/message", e);
        }
    }

    // Call VoteGameId
    try {
        console.log(`Attempting to vote game ID for match ${dummyMatchId}...`);
        const response = await GrpcManager.voteGameId(dummyMatchId, summonerName, 123456);
        console.log('Vote Game ID Response:', response);
    } catch (e) {
        // Expected error: Session/Match not found
        console.log('Vote Game ID Result (Expected Error):', e.message);
    }

    console.log("Test execution finished.");
    process.exit(0);
})().catch(err => {
    console.error("Test failed:", err);
    process.exit(1);
});
