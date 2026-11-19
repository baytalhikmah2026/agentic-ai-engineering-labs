// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

/// Test Euro (tEUR): a test token for the course. It has no value and lives only on a local chain.
contract TestEuro {
    string public constant name = "Test Euro";
    string public constant symbol = "tEUR";
    uint8 public constant decimals = 2; // amounts are counted in cents
    address public immutable owner;
    uint256 public totalSupply;
    mapping(address => uint256) public balanceOf;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Payment(address indexed from, address indexed to, uint256 value, string memo);

    constructor() {
        owner = msg.sender;
    }

    function mint(address to, uint256 value) external {
        require(msg.sender == owner, "only the owner can mint");
        totalSupply += value;
        balanceOf[to] += value;
        emit Transfer(address(0), to, value);
    }

    function transfer(address to, uint256 value) public returns (bool) {
        require(balanceOf[msg.sender] >= value, "balance too low");
        balanceOf[msg.sender] -= value;
        balanceOf[to] += value;
        emit Transfer(msg.sender, to, value);
        return true;
    }

    /// A transfer with a memo, so an AP2 payment mandate can be found on the chain.
    function pay(address to, uint256 value, string calldata memo) external returns (bool) {
        transfer(to, value);
        emit Payment(msg.sender, to, value, memo);
        return true;
    }
}
