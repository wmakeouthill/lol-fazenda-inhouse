const GrpcManager = require('./src/grpc/grpc_manager');

console.log('Testing GrpcManager...');
try {
    GrpcManager.init('localhost:50052');
    console.log('GrpcManager initialized. Waiting for connection...');

    // Keep alive
    setInterval(() => { }, 1000);
} catch (e) {
    console.error('Error:', e);
}
