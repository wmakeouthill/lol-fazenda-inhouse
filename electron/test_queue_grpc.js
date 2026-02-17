
const GrpcManager = require('./src/grpc/grpc_manager');

(async () => {
    console.log('Testing QueueService via gRPC...');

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

    const summonerName = "TestQueueUser";

    // Start Stream to listen for events
    // Mock session ID
    GrpcManager.startStream(summonerName, "test-session-id", (event) => {
        console.log(`[Event Received] Type: ${event.event_type}`);
        if (event.payload_json) {
            console.log(`[Event Payload] ${event.payload_json}`);
        }
    });

    // Wait a bit for stream setup
    await new Promise(r => setTimeout(r, 1000));

    // Join Queue
    try {
        console.log(`Joining queue as ${summonerName}...`);
        const response = await GrpcManager.joinQueue(summonerName, "top", "mid");
        console.log('Join Queue Response:', response);
    } catch (e) {
        console.error('Join Queue Error:', e);
    }

    // Wait for events
    await new Promise(r => setTimeout(r, 3000));

    // Leave Queue
    try {
        console.log(`Leaving queue as ${summonerName}...`);
        const response = await GrpcManager.leaveQueue(summonerName);
        console.log('Leave Queue Response:', response);
    } catch (e) {
        console.error('Leave Queue Error:', e);
    }

    // Wait for events
    await new Promise(r => setTimeout(r, 2000));

    console.log("Test execution finished.");
    process.exit(0);
})().catch(err => {
    console.error("Test failed:", err);
    process.exit(1);
});
