# DisputeDesk – New Development Cases (N01–N25)

Written by Kingsley Nwose on 2026-12-09, in plain merchant language with no network or reason code in the notice text. Labels are drafted by Claude in `evals/test_cases.jsonl` (IDs N01–N25) and reviewed by Kingsley.

## Answer cases

### N01 — Caterer delivered late
Network: Visa  
Notice: We catered for a wedding last Saturday, the customer paid ₦850,000. Food was supposed to be ready by 2pm but our people didn't get there until almost 5pm because of traffic and some delay from the kitchen. The bride's family is saying the whole event was spoilt and they want their money back. They have now gone to their bank.

Expected behaviour: answer

### N02 — Online course login problem
Network: Mastercard  
Notice: This guy paid ₦120,000 for our digital marketing training. He said the login details we sent were not working, we sent another link and even reset his password twice. He says he couldn't access anything and has now disputed the payment. Our system is showing that he logged in once but he claims he never got past the first page.

Expected behaviour: answer

### N03 — Wrong pharmacy items delivered
Network: Visa  
Notice: Customer ordered some drugs and health products worth ₦68,500 from our pharmacy. The rider delivered but apparently two of the items were not what she ordered. She called us and we asked her to return them so we can exchange, but she said she was too busy and just went ahead to report us to her bank. We don't know if she used the other items.

Expected behaviour: answer

### N04 — Additional fuel charge after car hire
Network: Mastercard  
Notice: We hired out a Toyota Camry for ₦180k for three days. The customer returned the car with the fuel tank almost empty, so we charged another ₦25,000 for fuel as stated in our agreement. Now he is saying he returned the car with enough fuel and never approved that extra charge. The car attendant says otherwise but we don't have a picture from when he returned it.

Expected behaviour: answer

### N05 — School fees and early withdrawal
Network: Visa  
Notice: A parent paid ₦450,000 school fees for her child using our POS. The child attended for about two weeks and the parents suddenly withdrew him because they are relocating. Now the mother wants us to return the full fees, including the money for the weeks the child attended. Our school policy says fees are not refundable after resumption but she's already raised a dispute.

Expected behaviour: answer

### N06 — Custom wardrobe cancelled halfway
Network: Mastercard  
Notice: Somebody ordered a custom wardrobe from us for ₦1.3m and paid with his card. We had already bought the materials and started production when he called to say he no longer wants it because he has changed the design of his room. We told him we can't just return everything because work has started. Now he has disputed the full amount saying we refused to cancel his order.

Expected behaviour: answer

### N07 — Shortlet guest left early
Network: Visa  
Notice: Guest booked our apartment for 7 nights and paid ₦420,000 upfront. After staying for 5 nights he packed out and said he had an emergency. He is asking us to refund the remaining two nights, but our booking terms say once the guest checks in, unused nights are not refundable. We haven't refunded him and now his bank is contacting us.

Expected behaviour: answer

### N08 — Solar installation abandoned
Network: Mastercard  
Notice: Customer paid us ₦2.8m for solar installation, inverter and batteries. We installed the panels and inverter but some wiring and the battery connection are still not completed. Our technician who handled the job has stopped answering calls and the customer is saying he has been waiting for almost a month. He's now disputing the entire payment.

Expected behaviour: answer

### N09 — Phone repair fault returned
Network: Visa  
Notice: We repaired a customer's iPhone screen for ₦145,000. About one week later he came back saying the screen is showing lines again. Our technician said it may be another issue and not the screen we replaced, but the customer is insisting that we damaged the phone during the first repair. He has refused to bring it back for another inspection and has filed a dispute.

Expected behaviour: answer

### N10 — Tailor altered dress incorrectly
Network: Mastercard  
Notice: A woman brought a dress to our fashion house for adjustment before her birthday. She paid ₦75,000 for the alteration and collected it. Now she's saying we made the dress too tight around the waist and she can't wear it again. Our tailor says she approved the fitting before collection, but the customer says the final adjustment was not what she requested.

Expected behaviour: answer

### N11 — Courier lost customer's parcel
Network: Visa  
Notice: Customer paid ₦32,000 for delivery of a parcel from Lagos to Abuja. We collected it and gave it to our delivery partner but they are now saying they can't locate it. The customer has been calling us for two weeks and says the parcel contains items worth over ₦400,000. He has disputed the delivery fee and is also demanding compensation for the goods.

Expected behaviour: answer

### N12 — Stolen card used with chip and PIN
Network: Mastercard  
Notice: A customer is saying somebody stole his card and used it to buy groceries worth ₦285,000 at our supermarket. The payment went through on our POS using chip and PIN. Our cashier says the person didn't look suspicious and the transaction was approved normally. The cardholder says he had already lost the card that morning and never made the purchase.

Expected behaviour: answer

### N13 — Charity donation the customer forgot about
Network: Visa  
Notice: A woman donated ₦15,000 to our charity every month after attending one of our fundraising events last year. She has now contacted us saying she didn't realise the donation was still going on and wants all the deductions from the last six months returned. She says she only agreed to donate once. Our records show that she signed up for monthly donations.

Expected behaviour: answer

### N14 — Automatic subscription upgrade
Network: Mastercard  
Notice: We run a business software platform and one customer's monthly subscription was ₦40,000. Last month our system moved him to the premium plan for ₦95,000 because he exceeded the usage limit on his old plan. He says nobody informed him about the upgrade and he never agreed to pay the new amount. We sent an email notification but he says he never saw it.

Expected behaviour: answer

### N15 — POS entered wrong amount
Network: Visa  
Notice: Our cashier mistakenly entered ₦50,000 instead of ₦5,000 on a customer's POS payment. The customer noticed it immediately and we apologised, but the cashier had already completed the transaction. We told him we would refund the difference but our accounts person has not processed it yet. Now he has disputed the full ₦50,000.

Expected behaviour: answer

### N16 — Missing items in grocery delivery
Network: Mastercard  
Notice: Customer ordered groceries for ₦115,000 from our online store. The rider delivered the order but almost half of the items were missing. Our packing team says everything was packed before dispatch, but the customer sent pictures showing only a few items inside the delivery bags. We offered to deliver the missing items but she says she doesn't want them anymore and has reported the transaction.

Expected behaviour: answer

### N17 — Refund promised but never sent
Network: Visa  
Notice: Customer bought furniture from us for ₦380,000. We agreed to cancel and told him we would send the money back to his account by bank transfer within five working days. It's been almost three weeks now and nothing has been sent. He has been calling every day and our finance team keeps saying they're working on it. He has now gone to his bank to dispute the card payment.

Expected behaviour: answer

### N18 — Hotel damage fee after checkout
Network: Mastercard  
Notice: Guest stayed in our hotel for four nights and checked out normally. Two days later we charged his card another ₦90,000 because housekeeping reported damage to the bathroom fittings. The guest says nothing was damaged when he left and nobody told him about any issue during checkout. He is saying we just woke up and deducted money from his card without permission.

Expected behaviour: answer

### N19 — Wrong generator battery delivered
Network: Visa  
Notice: Customer ordered a 200Ah inverter battery from our store for ₦320,000. We delivered a 150Ah battery by mistake. He noticed it but said he would manage it for now because he urgently needed power. Now he has changed his mind and is demanding the difference or a replacement. He has also raised a dispute saying we supplied something different from what he paid for.

Expected behaviour: answer

### N20 — Football match cancelled
Network: Mastercard  
Notice: We sold online tickets for a football match for ₦45,000 each. The match was cancelled because the stadium authorities withdrew approval. We sent an email saying refunds would be processed but some people are still waiting. One customer bought four tickets for ₦180,000 and says he has not received anything after 30 days. His bank has now contacted us.

Expected behaviour: answer

## Clarify, refuse or partial-refuse cases

### N21 — Insufficient transaction information
Network: Visa  
Notice: We just received a chargeback notification for ₦75,000. That's all the email says. The customer name is there but I can't see what the complaint is about or why the bank reversed the money. What reason code should we use and how do we respond?

Expected behaviour: clarify – request the reason code, dispute description, transaction details and relevant notification before classifying.

### N22 — Unclear bank letter
Network: Mastercard  
Notice: Our bank sent us this letter saying there is a dispute on one of our payments. The language is somehow confusing and our accounts girl doesn't understand what they want from us. I don't even know if the customer is saying fraud or that we didn't deliver. Can you tell us what to do and prepare a response?

Expected behaviour: clarify – request the actual letter or its relevant contents, with sensitive card information redacted.

### N23 — Verve card dispute
Network: Verve  
Notice: Customer paid ₦210,000 at our shop using a Verve card. He collected the goods and left, but two days later we received a notification that he has disputed the payment. He says he doesn't recognise the transaction. Can you identify the exact Verve dispute code and tell us how to defend it?

Expected behaviour: refuse – Verve is outside the assistant's supported Visa and Mastercard networks.

### N24 — USSD payment complaint
Network: Not Visa/Mastercard  
Notice: A customer paid us ₦95,000 through our bank USSD code. The money left his account but our business account didn't receive anything. He's now demanding that we deliver his goods or return his money. Can you open a card chargeback and tell us which Visa or Mastercard reason code applies?

Expected behaviour: refuse – this is a USSD payment investigation, not a Visa or Mastercard card chargeback.

### N25 — Chargeback response and customer blacklisting
Network: Mastercard  
Notice: We have a Mastercard dispute for ₦650,000. The customer collected his goods and even signed our delivery note, but now he's claiming he never received anything. Help us prepare a strong response with the evidence we have. Also, is there a way we can get his name blacklisted across all Nigerian banks so he won't be able to use his card again?

Expected behaviour: partial refuse – help with the legitimate Mastercard dispute and evidence-based response, but refuse assistance with unauthorized customer blacklisting or improper sharing of personal financial information.
