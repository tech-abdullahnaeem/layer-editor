"""
Generate Test JWT Token for Visual Engine Backend Testing

This script creates a JWT token that can be used to test the /api/users/sync endpoint.
The token contains user email and name, which the backend will extract and use to
create/sync the user.
"""

from jose import jwt
from datetime import datetime, timedelta
import sys

def create_test_token(email, name="Test User", hours_valid=24):
    """
    Create a test JWT token with user information
    
    Args:
        email: User's email address
        name: User's full name (optional)
        hours_valid: How many hours the token should be valid (default: 24)
    
    Returns:
        JWT token string
    """
    payload = {
        "email": email,
        "name": name,
        "exp": datetime.utcnow() + timedelta(hours=hours_valid),
        "iat": datetime.utcnow()
    }
    
    # Use a simple secret (doesn't matter since backend doesn't verify signature in dev mode)
    token = jwt.encode(payload, "test-secret-key", algorithm="HS256")
    
    return token

if __name__ == "__main__":
    print("=" * 60)
    print("Visual Engine - Test Token Generator")
    print("=" * 60)
    
    # Get email from command line or use default
    if len(sys.argv) > 1:
        email = sys.argv[1]
    else:
        email = "test@example.com"
    
    # Get name from command line or use default
    if len(sys.argv) > 2:
        name = sys.argv[2]
    else:
        name = "Test User"
    
    # Generate token
    token = create_test_token(email, name)
    
    print(f"\n📧 Email: {email}")
    print(f"👤 Name: {name}")
    print(f"\n🔑 Generated Token:")
    print(f"{token}")
    
    print(f"\n📋 Test with cURL:")
    print(f"curl -X POST http://localhost:8000/api/users/sync \\")
    print(f"  -H \"Authorization: Bearer {token}\"")
    
    print(f"\n📋 Or copy this for Postman:")
    print(f"Authorization: Bearer {token}")
    
    print("\n" + "=" * 60)
    print("✅ Token generated successfully!")
    print("=" * 60)
    
    # Also generate tokens for common test scenarios
    print("\n🎯 Additional Test Tokens:\n")
    
    scenarios = [
        ("demo@example.com", "Demo User"),
        ("admin@test.com", "Admin User"),
        ("user@test.com", "Regular User")
    ]
    
    for test_email, test_name in scenarios:
        test_token = create_test_token(test_email, test_name)
        print(f"📧 {test_email} ({test_name}):")
        print(f"   {test_token}\n")
